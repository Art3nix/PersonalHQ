"""Runs the tests on a throwaway SQLite file, or on TEST_DATABASE_URL if it is set.

The tables are dropped after every test, so only point it at an empty database.
"""

import os
import tempfile

tempfile.tempdir = tempfile.mkdtemp()  # The demo keeps its own database file there
DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tempfile.tempdir}/test.db"
os.environ.update(
    SECRET_KEY="test", ENCRYPTION_KEY="0" * 32, FLASK_CONFIG="local_testing",
    DATABASE_URL=DATABASE_URL, LOCAL_TEST_DATABASE_URL=DATABASE_URL,
    MAIL_DEFAULT_SENDER="kairos@example.com"
)
os.environ.pop("TEST_AI_NUDGES", None)

# pylint: disable=wrong-import-position
from datetime import timedelta

import pytest

from personalhq import create_app, models
from personalhq.extensions import bcrypt, db, limiter
from personalhq.models.habits import HabitFrequency
from personalhq.services.time_service import get_logical_today, get_utc_now


@pytest.fixture(scope="session")
def app():
    app = create_app("local_testing")
    limiter.enabled = False
    bcrypt._log_rounds = 4  # Hashing is slow on purpose, which tests do not need
    return app


@pytest.fixture(autouse=True)
def database(app):
    with app.app_context():
        db.create_all()
        db.session.add_all([models.Plan("Basic", 0, 1), models.Plan("Pro", 9, 2)])
        db.session.commit()
        yield
        db.session.remove()
        db.drop_all()


def make_user(email, plan_id):
    user = models.User(email, "Sam", "Test", "password123")
    user.timezone = "UTC"
    user.day_reset_hour = 0
    db.session.add(user)
    db.session.flush()
    now = get_utc_now()
    db.session.add(models.Subscription(user.id, plan_id, now - timedelta(days=1), now + timedelta(days=30)))
    db.session.commit()
    return user


@pytest.fixture
def user(database):
    return make_user("pro@example.com", 2)


@pytest.fixture
def other_user(database):
    return make_user("other@example.com", 2)


@pytest.fixture
def basic_user(database):
    return make_user("basic@example.com", 1)


@pytest.fixture
def login(app):
    """Returns a client that is signed in as the given user."""
    def _login(user):
        client = app.test_client()
        response = client.post("/auth/login", data={"email": user.email, "password": "password123"})
        assert response.status_code == 302
        return client
    return _login


@pytest.fixture
def make_habit():
    """Creates a habit with logs. days_ago is a list of days someone did all of it."""
    def _make(user, name="Read", days_ago=(), target=1, frequency=HabitFrequency.DAILY, **fields):
        habit = models.Habit(
            user_id=user.id, name=name, icon="book-open", frequency=frequency, target_count=target, **fields
        )
        db.session.add(habit)
        db.session.flush()
        for days in days_ago:
            db.session.add(models.HabitLog(
                habit_id=habit.id, completed_date=get_logical_today(user) - timedelta(days=days),
                progress=target, target_at_time=target
            ))
        db.session.commit()
        return habit
    return _make
