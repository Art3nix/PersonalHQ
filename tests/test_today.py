from datetime import datetime, timedelta, timezone

import pytest

from personalhq import models
from personalhq.extensions import db, mail
from personalhq.models.focussessions import SessionStatus
from personalhq.services import nudge_service, time_service
from personalhq.services.nudge_service import send_nudge_if_due
from personalhq.services.time_service import get_logical_today
from personalhq.services.today_service import (
    get_day_size, load_usual_minutes, note_visit, set_day_size, suggest_for, unfinished_sessions_query, usual_minute
)


@pytest.fixture
def clock(monkeypatch):
    """Sets the current time in UTC."""
    def _set(*parts):
        class Frozen(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(*parts, tzinfo=timezone.utc)
        monkeypatch.setattr(time_service, "datetime", Frozen)
    return _set


def make_session(user, days_ago=0, status=SessionStatus.NOT_STARTED, name="Write"):
    session = models.FocusSession(
        user_id=user.id, name=name, target_date=get_logical_today(user) - timedelta(days=days_ago),
        target_duration_minutes=50, status=status, queue_order=1, total_paused_seconds=0
    )
    db.session.add(session)
    db.session.commit()
    return session


# ── The day boundary ──

@pytest.mark.parametrize("reset, hour, expected_day", [
    (0, 1, 10), (4, 3, 9), (4, 4, 10), (22, 21, 10), (22, 22, 11), (23, 12, 10)
])
def test_logical_day(user, clock, reset, hour, expected_day):
    user.day_reset_hour = reset
    clock(2026, 3, 10, hour)
    assert get_logical_today(user).day == expected_day


def test_unknown_time_zone_falls_back_to_utc(user, clock):
    user.timezone = "Mars/Base"
    clock(2026, 3, 10, 12)
    assert get_logical_today(user).day == 10


# ── Coming back ──

@pytest.mark.parametrize("days, is_away", [(1, False), (2, False), (3, True), (40, True)])
def test_a_gap_is_remembered_once(user, days, is_away):
    user.last_active_on = get_logical_today(user) - timedelta(days=days)
    user.nudges_unanswered = 3
    assert note_visit(user)
    assert bool(user.away_since) == is_away
    assert user.nudges_unanswered == 0
    assert not note_visit(user)


def test_first_visit_is_not_a_return(user):
    note_visit(user)
    assert user.away_since is None


def test_welcome_back_shows_what_counts_and_goes_away(user, make_habit, login):
    make_habit(user, days_ago=[10, 11, 12])
    make_session(user, days_ago=8)
    user.last_active_on = get_logical_today(user) - timedelta(days=6)
    db.session.commit()
    client = login(user)
    html = client.get("/dashboard/").get_data(as_text=True)
    assert "Good to see you again." in html
    assert "3 times so far" in html
    client.post("/dashboard/day-size", data={"size": "light"})
    assert "Good to see you again." not in client.get("/dashboard/").get_data(as_text=True)
    assert get_day_size(user, get_logical_today(user)) == "light"


def test_unfinished_sessions_can_be_picked_up_for_two_weeks(user, login):
    recent, old = make_session(user, days_ago=9), make_session(user, days_ago=15)
    done = make_session(user, days_ago=2, status=SessionStatus.FINISHED)
    today = get_logical_today(user)
    assert unfinished_sessions_query(user.id, today).all() == [recent]
    login(user).post("/actions/focus/carry-over")
    assert recent.target_date == today
    assert old.target_date != today and done.target_date != today


# ── Day size and suggestions ──

def test_day_size_lasts_one_day(user):
    today = get_logical_today(user)
    set_day_size(user, "rest", today)
    assert get_day_size(user, today) == "rest"
    assert get_day_size(user, today + timedelta(days=1)) == "full"
    set_day_size(user, "enormous", today)
    assert get_day_size(user, today) == "rest"


def test_usual_minute_crosses_midnight():
    assert usual_minute([23 * 60 + 50, 10, 23 * 60 + 55, 5]) in (0, 1439)
    assert usual_minute([600, 600]) is None
    assert usual_minute([0, 360, 720, 1080]) is None


def test_usual_minutes_ignore_days_filled_in_later(user, make_habit):
    habit = make_habit(user, days_ago=range(1, 9))
    for log in habit.logs:
        log.logged_at = datetime.combine(log.completed_date, datetime.min.time()) + timedelta(days=9, hours=8)
    db.session.commit()
    assert load_usual_minutes(user, [habit.id], get_logical_today(user)) == {}
    for log in habit.logs:
        log.logged_at = datetime.combine(log.completed_date, datetime.min.time()) + timedelta(hours=8)
    db.session.commit()
    assert load_usual_minutes(user, [habit.id], get_logical_today(user)) == {habit.id: 480}


def test_suggestions_are_few_and_shrink_with_the_day(user, make_habit):
    for name in "ABCDE":
        make_habit(user, name=name)
    make_session(user)
    today = get_logical_today(user)
    assert [s.title for s in suggest_for(user, 600)] == ["Write", "A", "B"]
    set_day_size(user, "light", today)
    assert [s.title for s in suggest_for(user, 600)] == ["A", "B", "C"]
    set_day_size(user, "rest", today)
    assert suggest_for(user, 600) == []


def test_a_habit_paused_a_few_days_ago_comes_first(user, make_habit):
    make_habit(user, name="Steady", days_ago=range(1, 20))
    make_habit(user, name="Paused", days_ago=[2, 3])
    make_habit(user, name="Long gone", days_ago=[9])
    suggestions = suggest_for(user, 600)
    assert [s.title for s in suggestions] == ["Paused", "Steady", "Long gone"]
    assert "a few days ago" in suggestions[0].reason


def test_finished_things_are_not_suggested(user, make_habit):
    make_habit(user, days_ago=[0])
    make_session(user, status=SessionStatus.FINISHED)
    assert suggest_for(user, 600) == []


# ── Nudges ──

@pytest.fixture
def nudged(user, make_habit):
    make_habit(user, tiny_version="One page", trigger="After coffee")
    user.nudge_hour = 9
    user.last_active_on = get_logical_today(user) - timedelta(days=1)
    db.session.commit()
    return user


NINE = datetime(2026, 3, 10, 9, 0)


def test_nudge_has_one_suggestion_and_the_small_version(nudged):
    with mail.record_messages() as sent:
        assert send_nudge_if_due(nudged, NINE)
    assert "Read" in sent[0].body and "One page" in sent[0].body and "After coffee" in sent[0].body


def test_nudge_backs_off_and_starts_again_after_a_visit(nudged):
    with mail.record_messages() as sent:
        assert [send_nudge_if_due(nudged, NINE) for _ in range(5)] == [True, True, True, False, False]
    assert "last note for now" in sent[-1].body
    note_visit(nudged)
    assert nudged.nudges_unanswered == 0


def test_no_nudge_when_off_wrong_hour_already_here_or_resting(nudged):
    today = get_logical_today(nudged)
    assert not send_nudge_if_due(nudged, NINE.replace(hour=10))
    set_day_size(nudged, "rest", today)
    assert not send_nudge_if_due(nudged, NINE)
    nudged.day_size_on = None
    nudged.last_active_on = today
    assert not send_nudge_if_due(nudged, NINE)
    nudged.last_active_on = None
    nudged.nudge_hour = None
    assert not send_nudge_if_due(nudged, NINE)


def test_a_failing_mail_server_uses_up_the_attempt(nudged, monkeypatch):
    def fail(_message):
        raise OSError("mail server is down")
    monkeypatch.setattr(nudge_service.mail, "send", fail)
    with pytest.raises(OSError):
        send_nudge_if_due(nudged, NINE)
    db.session.rollback()
    assert nudged.nudges_unanswered == 1
