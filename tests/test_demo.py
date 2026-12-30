"""The public demo: open to anyone, full of sample data, and unable to touch real accounts."""

import re
from datetime import timedelta

import pytest

from personalhq import demo, models
from personalhq.extensions import db
from personalhq.services.time_service import get_utc_now

PAGES = ["/dashboard/", "/habits/", "/habits/calendar", "/focus-planner/", "/inbox/", "/journals/", "/identity/", "/life/"]


@pytest.fixture(autouse=True)
def fresh_limits():
    demo._limiter.storage.reset()


@pytest.fixture
def demo_app(app):
    """The app behind /demo, with only this test's visitors in it."""
    app.test_client().get("/demo/dashboard/")
    lazy = app.wsgi_app.app.mounts[demo.PREFIX]
    with lazy._app.app_context():
        for user in models.User.query.all():
            demo.delete_demo_user(user)
        db.session.commit()
    demo._limiter.storage.reset()
    return lazy._app


def count(demo_app, model):
    with demo_app.app_context():
        return model.query.count()


@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens_without_an_account(demo_app, app, page):
    response = app.test_client().get("/demo" + page)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Sam" in html
    # Every link and form stays in the demo, apart from the ones to the public site
    leaving = set(re.findall(r'(?:href|action)="(/(?!demo/|static/)[^"]*)"', html))
    assert leaving <= {"/", "/auth/register", "/static/fonts/hanken-grotesk.woff2"}
    assert not re.search(r"['\"`]/actions/", html)


def test_the_sample_data_is_full(demo_app, app):
    client = app.test_client()
    client.get("/demo/dashboard/")
    for model in (models.Habit, models.JournalEntry, models.BrainDump, models.TimeBucket, models.Experience, models.FocusSession):
        assert count(demo_app, model) >= 3
    assert "Read ten pages" in client.get("/demo/habits/").get_data(as_text=True)


def test_nothing_reaches_the_real_database(demo_app, app, user):
    client = app.test_client()
    client.get("/demo/dashboard/")
    assert client.post("/demo/actions/capture", json={"content": "Only a test", "to": "inbox"}).status_code == 201
    assert models.User.query.count() == 1
    assert models.BrainDump.query.count() == 0
    assert models.UserActivity.query.count() == 0


def test_the_demo_cookie_does_not_open_a_real_account(demo_app, app, user):
    client = app.test_client()
    client.get("/demo/dashboard/")
    assert client.get("/dashboard/").status_code == 302
    cookie = client.get_cookie("kairos_demo", path="/demo")
    client.set_cookie("session", cookie.value)
    assert client.get("/dashboard/").status_code == 302


def test_opening_the_demo_keeps_you_signed_in(demo_app, app, user, login):
    client = login(user)
    client.get("/demo/dashboard/")
    assert client.get("/dashboard/").status_code == 200


def test_visitors_do_not_see_each_other(demo_app, app):
    first, second = app.test_client(), app.test_client()
    first.get("/demo/dashboard/")
    second.get("/demo/dashboard/")
    first.post("/demo/actions/capture", json={"content": "Mine alone", "to": "inbox"})
    assert "Mine alone" in first.get("/demo/inbox/").get_data(as_text=True)
    assert "Mine alone" not in second.get("/demo/inbox/").get_data(as_text=True)


def test_only_the_app_itself_is_open(demo_app, app):
    client = app.test_client()
    client.get("/demo/dashboard/")
    with demo_app.app_context():
        closed = [rule for rule in demo_app.url_map.iter_rules() if not demo.is_open(rule.endpoint)]
    assert {"auth", "billing", "settings"} <= {rule.endpoint.split(".")[0] for rule in closed}
    for rule in closed:
        if rule.endpoint in ("static", "landing.landing"):
            continue
        path = re.sub(r"<[^>]+>", "1", rule.rule)
        method = "GET" if "GET" in rule.methods else "POST"
        assert client.open("/demo" + path, method=method).status_code == 403, path


def test_an_old_copy_is_deleted_and_its_visitor_gets_a_new_one(demo_app, app):
    client = app.test_client()
    client.get("/demo/dashboard/")
    with demo_app.app_context():
        old = models.User.query.one()
        old.last_login = get_utc_now() - demo.KEEP_FOR - timedelta(minutes=1)
        db.session.commit()
    app.test_client().get("/demo/dashboard/")
    with demo_app.app_context():
        assert models.User.query.count() == 1
        assert models.Experience.query.count() == models.BucketExperience.query.count()
        assert models.HabitLog.query.join(models.Habit).count() == models.HabitLog.query.count()
    # Its visitor can not slip into the newer copy, not even if the id is used again
    assert client.post("/demo/actions/capture", json={"content": "Hello", "to": "inbox"}).status_code == 410
    assert client.get("/demo/dashboard/").status_code == 200
    assert count(demo_app, models.User) == 2


def test_the_number_of_copies_is_limited(demo_app, app, monkeypatch):
    monkeypatch.setattr(demo, "MAX_VISITORS", 2)
    for _ in range(4):
        assert app.test_client().get("/demo/dashboard/").status_code == 200
    assert count(demo_app, models.User) == 2


def test_one_address_can_not_open_endless_copies(demo_app, app):
    statuses = [app.test_client().get("/demo/dashboard/").status_code for _ in range(21)]
    assert statuses[-2:] == [200, 429]


def test_the_demo_uses_the_visitors_time_zone(demo_app, app):
    app.test_client().get("/demo/?tz=Asia/Tokyo", follow_redirects=True)
    app.test_client().get("/demo/dashboard/?tz=../../etc/passwd")
    with demo_app.app_context():
        assert [u.timezone for u in models.User.query.order_by(models.User.id)] == ["Asia/Tokyo", "UTC"]


def test_search_engines_skip_the_demo(demo_app, app):
    client = app.test_client()
    assert "noindex" in client.get("/demo/dashboard/").headers["X-Robots-Tag"]
    assert "X-Robots-Tag" not in client.get("/").headers
    assert "Disallow: /demo" in client.get("/robots.txt").get_data(as_text=True)


def test_kairos_works_when_the_demo_is_broken(app, monkeypatch):
    def broken():
        raise RuntimeError("no disk")
    monkeypatch.setitem(app.wsgi_app.app.mounts, demo.PREFIX, demo._LazyDemo(broken))
    assert app.test_client().get("/demo/dashboard/").status_code == 503
    assert app.test_client().get("/").status_code == 200
