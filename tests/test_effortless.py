from datetime import date, timedelta

import pytest

from personalhq import models
from personalhq.extensions import db
from personalhq.models.focussessions import SessionStatus
from personalhq.services import focus_service, invite_service
from personalhq.services.capture_service import capture
from personalhq.services.time_service import get_logical_today, get_utc_now

SATURDAY, MONDAY = date(2026, 3, 7), date(2026, 3, 9)


def run_for(session, minutes):
    """Makes it look as if the timer was started this long ago."""
    session.start_time = get_utc_now() - timedelta(minutes=minutes)
    db.session.commit()


def started(user, name=None, minutes=None, ran=0):
    session = focus_service.start_now(user, name, minutes)
    run_for(session, ran)
    return session


# ── Deep work ──

def test_starting_needs_nothing_and_the_timer_shows(user, login):
    client = login(user)
    assert client.post("/actions/focus/start").status_code == 201
    session = models.FocusSession.query.one()
    assert (session.name, session.target_duration_minutes) == (focus_service.DEFAULT_NAME, focus_service.DEFAULT_MINUTES)
    assert session.status == SessionStatus.IN_PROGRESS
    assert 'id="deep-work-start"' not in client.get("/dashboard/").get_data(as_text=True)


def test_stopping_records_the_real_time_and_can_be_undone(user, login):
    session = started(user, "Thesis", 50, ran=23)
    client = login(user)
    data = client.post(f"/actions/focus/{session.id}/finish").get_json()
    assert (data["counted"], data["minutes"], data["planned"], data["left_running"]) == (True, 23, 50, False)
    assert client.post(f"/actions/focus/{session.id}/reopen", json={"planned": 50}).status_code == 200
    assert (session.status, session.target_duration_minutes) == (SessionStatus.IN_PROGRESS, 50)
    assert focus_service.get_session_time_data(session.id)["elapsed_seconds"] in range(23 * 60 - 2, 23 * 60 + 5)


def test_not_counting_it_brings_the_plan_back(user, login):
    session = started(user, "Thesis", 50, ran=23)
    client = login(user)
    planned = client.post(f"/actions/focus/{session.id}/finish").get_json()["planned"]
    client.post(f"/actions/focus/{session.id}/clear", json={"planned": planned})
    assert (session.status, session.target_duration_minutes) == (SessionStatus.NOT_STARTED, 50)


def test_a_false_start_leaves_nothing_behind(user):
    assert focus_service.finish_session(started(user)) == {"counted": False}
    assert models.FocusSession.query.count() == 0


def test_a_false_start_keeps_what_was_named(user):
    session = started(user, "Thesis")
    focus_service.finish_session(session)
    assert session.status == SessionStatus.NOT_STARTED


@pytest.mark.parametrize("ran, minutes, left_running", [(120, 120, False), (9 * 60, 25, True)])
def test_long_sessions_count_but_forgotten_timers_do_not(user, ran, minutes, left_running):
    result = focus_service.finish_session(started(user, "Thesis", 25, ran=ran))
    assert (result["minutes"], result["left_running"]) == (minutes, left_running)


def test_a_timer_forgotten_for_days_is_settled(user, login):
    session = started(user, "Thesis", 25, ran=3 * 24 * 60)
    session.target_date -= timedelta(days=3)
    db.session.commit()
    login(user).get("/dashboard/")
    assert (session.status, session.target_duration_minutes) == (SessionStatus.FINISHED, 25)


def test_a_session_survives_the_day_rolling_over(user, login):
    session = started(user, "Thesis", ran=30)
    session.target_date -= timedelta(days=1)
    db.session.commit()
    html = login(user).get("/dashboard/").get_data(as_text=True)
    assert session.status == SessionStatus.IN_PROGRESS
    assert '"Thesis"' in html


def test_only_one_timer_runs(user):
    first, second = started(user, "One"), started(user, "Two")
    assert (first.status, second.status) == (SessionStatus.PAUSED, SessionStatus.IN_PROGRESS)
    assert focus_service.start_now(user) == second
    focus_service.resume_session(first.id)
    assert (first.status, second.status) == (SessionStatus.IN_PROGRESS, SessionStatus.PAUSED)


def test_work_without_the_timer_counts(user, login):
    login(user).post("/actions/focus/log", json={"minutes": 50})
    session = models.FocusSession.query.one()
    assert (session.status, session.target_duration_minutes) == (SessionStatus.FINISHED, 50)


def test_it_learns_the_usual_length_and_identity(user):
    writer = models.Identity(user_id=user.id, name="Writer")
    db.session.add(writer)
    db.session.flush()
    for minutes in (40, 45, 90):
        focus_service.log_past(user, minutes, "Thesis").identity_id = writer.id
    db.session.commit()
    session = focus_service.start_now(user, "thesis")
    assert (session.target_duration_minutes, session.identity_id) == (45, writer.id)


@pytest.mark.parametrize("value", ["abc", None, "", -5, 10 ** 9, float("inf")])
def test_minutes_are_always_sensible(value):
    assert 1 <= focus_service.clamp_minutes(value) <= focus_service.MAX_MINUTES


def test_naming_it_afterwards(user, login):
    session = focus_service.log_past(user, 25)
    data = login(user).post(f"/actions/focus/{session.id}/details", json={"name": " Thesis\nintro "}).get_json()
    assert (data["name"], data["minutes"]) == ("Thesis intro", 25)


@pytest.mark.parametrize("action", ["finish", "reopen", "details", "clear"])
def test_sessions_of_others_are_out_of_reach(user, other_user, login, action):
    session = started(other_user, "Private", ran=10)
    assert login(user).post(f"/actions/focus/{session.id}/{action}", json={"name": "x"}).status_code == 404
    assert (session.name, session.status) == ("Private", SessionStatus.IN_PROGRESS)


@pytest.mark.parametrize("when, days, status", [
    ("today", 0, SessionStatus.NOT_STARTED), ("tomorrow", 1, SessionStatus.NOT_STARTED), ("now", 0, SessionStatus.IN_PROGRESS)
])
def test_planning_with_one_tap(user, login, when, days, status):
    login(user).post("/actions/focus/schedule", data={"name": "Thesis", "when": when})
    session = models.FocusSession.query.one()
    assert (session.target_date, session.status) == (get_logical_today(user) + timedelta(days=days), status)


def test_starting_a_later_session_moves_it_to_today(user, login):
    session = focus_service.add_session(user, "Thesis", day=get_logical_today(user) + timedelta(days=4))
    db.session.commit()
    login(user).post(f"/actions/focus/{session.id}/resume")
    assert session.target_date == get_logical_today(user)


# ── One line, any feature ──

@pytest.mark.parametrize("to, model", [
    ("inbox", "BrainDump"), ("focus", "FocusSession"), ("journal", "JournalEntry"), ("habit", "Habit"), ("life", "Experience")
])
def test_one_line_can_become_anything(user, login, to, model):
    client = login(user)
    assert client.post("/actions/capture", json={"content": "See \"it\" </script>", "to": to}).status_code == 201
    assert getattr(models, model).query.count() == 1
    for page in ("/dashboard/", "/life/", "/inbox/", "/habits/", "/focus-planner/", "/journals/"):
        html = client.get(page).get_data(as_text=True)
        assert 'See "it" </script>' not in html


@pytest.mark.parametrize("content, to", [("  ", "inbox"), (None, "habit"), ("Hi", "nowhere")])
def test_nothing_to_save(user, login, content, to):
    assert login(user).post("/actions/capture", json={"content": content, "to": to}).status_code == 400


def test_free_plan_limits_still_hold(basic_user, login, make_habit):
    client = login(basic_user)
    for to in ("journal", "life"):
        assert client.post("/actions/capture", json={"content": "Hi", "to": to}).status_code == 400
    for name in "abc":
        make_habit(basic_user, name=name)
    assert client.post("/actions/capture", json={"content": "Hi", "to": "habit"}).status_code == 400
    client.post("/actions/habits/create", data={"name": "Hi"})
    assert models.Habit.query.count() == 3


def test_a_thought_leaves_the_inbox_only_if_it_landed(basic_user, login):
    capture(basic_user, "Learn to sail", "inbox")
    thought_id = models.BrainDump.query.one().id
    client = login(basic_user)
    client.post(f"/actions/capture/thoughts/{thought_id}", data={"to": "life"})
    assert models.BrainDump.query.count() == 1
    client.post(f"/actions/capture/thoughts/{thought_id}", data={"to": "habit"})
    assert models.BrainDump.query.count() == 0
    assert models.Habit.query.one().name == "Learn to sail"


def test_thoughts_of_others_are_out_of_reach(user, other_user, login):
    capture(other_user, "Private", "inbox")
    login(user).post(f"/actions/capture/thoughts/{models.BrainDump.query.one().id}", data={"to": "habit"})
    assert models.BrainDump.query.count() == 1
    assert models.Habit.query.count() == 0


def test_an_experience_goes_to_the_current_bucket(user, other_user, login):
    today = get_logical_today(user)
    theirs = models.TimeBucket(user_id=other_user.id, name="Theirs", start_date=today, end_date=today)
    mine = models.TimeBucket(user_id=user.id, name="Mine", start_date=today, end_date=today)
    db.session.add_all([theirs, mine])
    db.session.commit()
    client = login(user)
    client.post("/actions/life/experiences/create", data={"name": "Sail"})
    client.post("/actions/life/experiences/create", data={"name": "Sneak", "bucket_id": theirs.id})
    assert [e.name for e in models.Experience.query] == ["Sail"]
    assert models.Experience.query.one().buckets[0].bucket == mine


def test_a_habit_needs_only_a_name(user, login):
    login(user).post("/actions/habits/create", data={"name": "Read"})
    assert models.Habit.query.one().icon == "target"


# ── One question a day ──

def kinds(user, first_day=MONDAY, days=5):
    """The questions for the working week, if none of them is answered."""
    found = (invite_service.pick_invite(user, first_day + timedelta(days=i)) for i in range(days))
    return [invite.kind for invite in found if invite]


def test_a_new_person_is_asked_for_one_habit(user):
    assert set(kinds(user)) == {"habit"}


def test_every_quiet_feature_gets_a_turn(user, make_habit):
    make_habit(user, days_ago=[1, 2, 3])
    assert sorted(kinds(user)) == ["focus", "identity", "inbox", "journal", "tiny"]


def test_the_free_plan_is_not_asked_about_pro_features(basic_user, make_habit):
    make_habit(basic_user, days_ago=[1, 2, 3])
    assert set(kinds(basic_user)) == {"focus", "inbox", "tiny"}
    assert invite_service.pick_invite(basic_user, SATURDAY).kind in {"focus", "inbox", "tiny"}


def test_features_in_use_are_left_alone(user, make_habit):
    make_habit(user, days_ago=[1, 2, 3], tiny_version="One page")
    models.Habit.query.one().identity = models.Identity(user_id=user.id, name="Reader")
    focus_service.log_past(user, 25)
    capture(user, "A line", "journal")
    capture(user, "A thought", "inbox")
    assert kinds(user, get_logical_today(user), 1) in ([], ["life"])


def test_life_comes_up_on_weekends(user, make_habit):
    make_habit(user)
    assert invite_service.pick_invite(user, SATURDAY).kind == "life"
    for name in "abc":
        capture(user, name, "life")
    models.TimeBucket.query.update({"start_date": SATURDAY})
    invite = invite_service.pick_invite(user, SATURDAY)
    assert invite.kind == "experience"
    invite_service.answer(user, "experience", invite.item_id, "plan")
    assert models.FocusSession.query.one().name.startswith("Plan: ")


def test_answering_or_skipping_ends_it_for_the_day(user, login, make_habit):
    make_habit(user)
    client = login(user)
    assert 'id="invite"' in client.get("/dashboard/").get_data(as_text=True)
    assert client.post("/actions/capture/invite", json={"kind": "skip"}).status_code == 200
    assert 'id="invite"' not in client.get("/dashboard/").get_data(as_text=True)
    assert invite_service.pick_invite(user, get_logical_today(user) + timedelta(days=1))


def test_a_rest_day_asks_nothing(user, login, make_habit):
    make_habit(user)
    client = login(user)
    client.post("/dashboard/day-size", data={"size": "rest"})
    assert 'id="invite"' not in client.get("/dashboard/").get_data(as_text=True)


def test_answers_do_what_they_say(user, login, make_habit):
    habit = make_habit(user)
    capture(user, "Call the bank", "inbox")
    thought = models.BrainDump.query.one()
    client = login(user)

    def reply(kind, value, item_id=None):
        response = client.post("/actions/capture/invite", json={"kind": kind, "value": value, "id": item_id})
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    reply("tiny", "One page", habit.id)
    assert habit.tiny_version == "One page"
    reply("identity", "Reader", habit.id)
    reply("identity", "reader", habit.id)
    assert models.Identity.query.count() == 1 and habit.identity.name == "Reader"
    assert reply("thought", "focus", thought.id)["started"]
    assert thought.processed and models.FocusSession.query.one().name == "Call the bank"
    reply("journal", "One line.")
    assert models.JournalEntry.query.count() == 1


def test_an_unfinished_plan_is_picked_up_again(user, make_habit):
    make_habit(user)
    today = get_logical_today(user)
    planned = focus_service.add_session(user, "Thesis", 90, today - timedelta(days=9))
    db.session.commit()
    invite = invite_service._focus(user, today)
    assert "Thesis" in invite.title
    assert invite_service.answer(user, "focus", invite.item_id, "")["started"]
    assert (planned.status, planned.target_duration_minutes, planned.target_date) == (SessionStatus.IN_PROGRESS, 25, today)
    assert models.FocusSession.query.count() == 1


@pytest.mark.parametrize("kind", ["tiny", "identity"])
def test_answers_cannot_reach_someone_elses_habit(user, other_user, login, make_habit, kind):
    habit = make_habit(other_user)
    response = login(user).post("/actions/capture/invite", json={"kind": kind, "value": "x", "id": habit.id})
    assert response.status_code == 400
    assert habit.tiny_version is None and habit.identity_id is None
