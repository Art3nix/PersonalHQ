from datetime import timedelta

from personalhq import models
from personalhq.extensions import db
from personalhq.models.habits import HabitFrequency
from personalhq.services.habit_service import current_count, get_habit_status, load_logs, load_rhythms
from personalhq.services.time_service import get_logical_today


def rhythm_of(user, habit):
    return load_rhythms([habit.id], get_logical_today(user))[habit.id]


def test_a_gap_never_takes_anything_away(user, make_habit):
    habit = make_habit(user, days_ago=[60, 61, 62, 20, 21])
    rhythm = rhythm_of(user, habit)
    assert (rhythm.week, rhythm.month, rhythm.total) == (0, 2, 5)
    assert rhythm.label == "2 days in the last 4 weeks"


def test_label_never_says_zero(user, make_habit):
    assert rhythm_of(user, make_habit(user, days_ago=[0])).label == "1 day in the last 4 weeks"
    assert rhythm_of(user, make_habit(user, days_ago=[90, 91])).label == "2 days so far"
    assert rhythm_of(user, make_habit(user)).label == "New"


def test_doing_something_never_makes_the_label_shrink(user, make_habit, login):
    habit = make_habit(user, days_ago=range(8, 18))
    data = login(user).post(f"/actions/habits/{habit.id}/toggle", json={}).get_json()
    assert data["rhythm"]["label"] == "11 days in the last 4 weeks"


def test_zero_rows_from_older_releases_do_not_count(user, make_habit):
    habit = make_habit(user, days_ago=[1])
    today = get_logical_today(user)
    db.session.add(models.HabitLog(
        habit_id=habit.id, completed_date=today - timedelta(days=2), progress=0, target_at_time=1
    ))
    db.session.commit()
    assert rhythm_of(user, habit).total == 1
    assert list(load_logs([habit.id], today - timedelta(days=7))[habit.id]) == [today - timedelta(days=1)]


def test_toggle_undoes_itself(user, make_habit, login):
    habit = make_habit(user, target=3)
    client = login(user)
    data = client.post(f"/actions/habits/{habit.id}/toggle", json={}).get_json()
    assert (data["habit_status"], data["count"], data["rhythm"]["total"]) == ("COMPLETED", 3, 1)
    data = client.post(f"/actions/habits/{habit.id}/toggle", json={}).get_json()
    assert (data["habit_status"], data["count"], data["rhythm"]["label"]) == ("OPEN", 0, "New")


def test_small_version_completes_the_day(user, make_habit, login):
    habit = make_habit(user, target=6, tiny_version="One glass")
    client = login(user)
    data = client.post(f"/actions/habits/{habit.id}/tiny", json={}).get_json()
    assert (data["habit_status"], data["is_tiny"], data["rhythm"]["week"]) == ("COMPLETED", True, 1)
    data = client.post(f"/actions/habits/{habit.id}/toggle", json={}).get_json()
    assert (data["habit_status"], data["is_tiny"], data["rhythm"]["total"]) == ("OPEN", False, 0)


def test_doing_a_habit_names_the_identity_it_votes_for(user, make_habit, login):
    identity = models.Identity(user_id=user.id, name="Reader", color="indigo")
    db.session.add(identity)
    db.session.flush()
    habit = make_habit(user, identity_id=identity.id)
    assert login(user).post(f"/actions/habits/{habit.id}/tiny", json={}).get_json()["identity"] == "Reader"


def test_part_of_the_target_is_a_day_shown_up(user, make_habit, login):
    habit = make_habit(user, target=6)
    data = login(user).post(f"/actions/habits/{habit.id}/log", json={}).get_json()
    assert (data["habit_status"], data["rhythm"]["week"]) == ("OPEN", 1)


def test_weekly_habit_adds_up_since_monday(user, make_habit):
    today = get_logical_today(user)
    monday = today - timedelta(days=today.weekday())
    habit = make_habit(user, target=2, frequency=HabitFrequency.WEEKLY)
    for day in (monday, monday - timedelta(days=1)):
        db.session.add(models.HabitLog(habit_id=habit.id, completed_date=day, progress=1, target_at_time=2))
    db.session.commit()
    logs = load_logs([habit.id], today - timedelta(days=7))[habit.id]
    assert current_count(habit, logs, today) == 1
    assert get_habit_status(habit, logs, today) == "OPEN"


def test_create_and_edit_keep_the_small_version(user, login):
    client = login(user)
    form = {"name": "Read", "icon": "book-open", "frequency": "DAILY", "target_count": "2", "tiny_version": " One page "}
    client.post("/actions/habits/create", data=form)
    habit = models.Habit.query.one()
    assert (habit.tiny_version, habit.target_count) == ("One page", 2)
    client.post(f"/actions/habits/{habit.id}/edit", data={**form, "tiny_version": ""})
    assert habit.tiny_version is None


def test_someone_elses_habit_is_off_limits(user, other_user, make_habit, login):
    habit = make_habit(other_user)
    assert login(user).post(f"/actions/habits/{habit.id}/tiny", json={}).status_code == 404
    assert models.HabitLog.query.count() == 0


def test_calendar_counts_a_perfect_weekly_habit_as_days_not_as_a_score(user, make_habit, login):
    make_habit(user, days_ago=[0], frequency=HabitFrequency.WEEKLY)
    html = login(user).get("/habits/calendar").get_data(as_text=True)
    assert "Days you showed up" in html
    assert "Score" not in html
