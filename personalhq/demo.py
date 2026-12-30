"""The public demo at /demo: the real app, filled with sample data and open without an account.

It is a second Flask app with its own throwaway SQLite file and its own cookie, so nothing in it
can reach real accounts. Every visitor gets a private copy of the sample data for a few hours.
"""

import hashlib
import hmac
import logging
import os
import secrets
import tempfile
import threading
from datetime import timedelta

from flask import jsonify, redirect, render_template, request, session
from flask import url_for as flask_url_for
from flask_login import current_user, login_user
from limits import parse
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter
from sqlalchemy.schema import CreateTable
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.wrappers import Response

from personalhq import models
from personalhq.extensions import db
from personalhq.services.demo_data import create_demo_user, delete_demo_user
from personalhq.services.time_service import get_utc_now

PREFIX = "/demo"
KEEP_FOR = timedelta(hours=6)
MAX_VISITORS = 300
CLEAN_UP_AT_ONCE = 20  # the visitor who triggers the clean-up waits for it, so keep it short

# Only what is listed here answers in the demo. New routes stay closed until someone adds them.
OPEN_BLUEPRINTS = {
    "capture", "habits_api", "habits_view", "braindumps_api", "braindumps_view", "time_buckets_api",
    "time_buckets_view", "focus_api", "focus_view", "identities_view", "journals_api", "journals_view"
}
OPEN_ENDPOINTS = {
    "dashboard.index", "dashboard.change_day_size", "dashboard.toggle_end_day",
    "identities_api.create_identity", "identities_api.edit_identity", "identities_api.delete_identity"
}

_limiter = FixedWindowRateLimiter(MemoryStorage())
_requests_per_visitor = parse("240 per minute")
_copies_per_visitor = parse("20 per hour")


def is_open(endpoint: str | None) -> bool:
    return endpoint in OPEN_ENDPOINTS or (endpoint or "").split(".")[0] in OPEN_BLUEPRINTS


def mount_demo(app, create_demo_app) -> None:
    """Serves the demo under /demo. It is only built when the first visitor opens it."""
    app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {PREFIX: _LazyDemo(create_demo_app)})


class _LazyDemo:
    """Builds the demo on first use, so a problem in it can never stop Kairos itself from starting."""

    def __init__(self, create_demo_app):
        self._create = create_demo_app
        self._app = None
        self._lock = threading.Lock()

    def __call__(self, environ, start_response):
        try:
            with self._lock:
                if self._app is None:
                    self._app = self._create()
        except Exception:  # pylint: disable=broad-exception-caught
            logging.getLogger(__name__).exception("The demo could not start")
            return Response("The demo is not available right now.", 503)(environ, start_response)
        return self._app(environ, start_response)


def configure_demo(app) -> None:
    """Runs before the extensions and blueprints, which read these settings."""
    # A cookie signed with the real key could be passed off as a real session
    key = hmac.new(str(app.config["SECRET_KEY"]).encode(), b"kairos demo", hashlib.sha256).hexdigest()
    app.config.update(
        IS_DEMO=True,
        SECRET_KEY=key,
        SESSION_COOKIE_NAME="kairos_demo",
        SESSION_COOKIE_PATH=PREFIX,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{_database_path(key)}",
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"timeout": 10}},
        MAIL_SUPPRESS_SEND=True,
        TEST_AI_NUDGES=False,
        GA_TRACKING_ID=None,
        MAX_CONTENT_LENGTH=64 * 1024
    )
    app.before_request(_let_visitor_in)
    app.after_request(_keep_out_of_search)

    def url_for(endpoint, **values):
        """Links to closed pages, such as the sign-up page, lead to the real site."""
        url = app.url_for(endpoint, **values)
        if is_open(endpoint) or not url.startswith(request.script_root):
            return url
        return request.script_root.removesuffix(PREFIX) + url[len(request.script_root):]

    app.jinja_env.globals["url_for"] = url_for


def create_demo_tables(app) -> None:
    with app.app_context():
        db.create_all()
        if not models.Plan.query.first():
            db.session.add(models.Plan("Pro", 9, 2))
            db.session.commit()


def _database_path(key: str) -> str:
    """The same file for every worker, and a new one whenever the tables change."""
    tables = "".join(str(CreateTable(table)) for table in db.metadata.sorted_tables)
    name = hashlib.sha256((key + tables).encode()).hexdigest()[:16]
    return os.path.join(tempfile.gettempdir(), f"kairos-demo-{name}.db")


def _let_visitor_in():
    address = request.remote_addr or ""
    if not _limiter.hit(_requests_per_visitor, address):
        return _refuse("That was a lot of clicks", "Please wait a minute and try again.", 429)

    if request.endpoint == "landing.landing":
        return redirect(flask_url_for("dashboard.index", **request.args))

    if not is_open(request.endpoint):
        # Unknown addresses go on to the normal "not found" page
        if request.endpoint is None or request.endpoint == "static":
            return None
        return _refuse("This part needs your own account", "The demo leaves it out. An account is free.", 403)

    if current_user.is_authenticated and current_user.email == session.get("demo_email"):
        return None

    session.clear()
    if request.method != "GET":
        return _refuse("This demo has ended", "Open it again to start with fresh sample data.", 410)
    if not _limiter.hit(_copies_per_visitor, address):
        return _refuse("That was a lot of demos", "Please wait an hour and try again.", 429)

    _clean_up()
    user = create_demo_user(f"{secrets.token_hex(12)}@demo.invalid", request.args.get("tz", ""))
    login_user(user)
    session["demo_email"] = user.email  # ids can come back after a clean-up, this can not
    return None


def _clean_up() -> None:
    """Deletes old copies, and the oldest ones when there are too many."""
    users = models.User.query.order_by(models.User.last_login)
    old = users.filter(models.User.last_login < get_utc_now() - KEEP_FOR).limit(CLEAN_UP_AT_ONCE).all()
    if not old:
        old = users.limit(max(0, users.count() - MAX_VISITORS + 1)).all()
    for user in old:
        delete_demo_user(user)
    db.session.commit()


def _refuse(title: str, text: str, status: int):
    if request.method != "GET" and request.accept_mimetypes.best != "text/html":
        return jsonify({"status": "error", "error": text, "message": text}), status
    return render_template("errors/demo.html", title=title, text=text, ended=status == 410), status


def _keep_out_of_search(response):
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    return response
