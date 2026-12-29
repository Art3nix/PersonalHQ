from datetime import datetime, timedelta

import pytest

from personalhq import models
from personalhq.extensions import db
from personalhq.services.time_service import get_utc_now
from personalhq.services.user_service import pick_reset_hour, recalculate_user_reset_hour


def on_days(*days):
    """Each day is a list of hours counted from its midnight, so 25.5 is 1:30 the next night."""
    start = datetime(2026, 12, 1)
    return [start + timedelta(days=day, hours=hour) for day, hours in enumerate(days) for hour in hours]


# Opens it at 8-9 AM and again between 11 PM and 2 AM. The long gap is the day, not the night.
MORNING_AND_BEDTIME = on_days(*[[8.2, 25.5], [8.8, 24.5], [8.5, 26.1], [8.1, 23.2], [9, 25.9], [8.4, 26.2]] * 2)
NIGHT_SHIFT = on_days(*[[16.5, 22, 25, 28, 31.2], [17, 23, 26, 29.5, 31.5], [16, 24, 27, 30, 31.8]] * 4)


@pytest.mark.parametrize("current", [3, 5, 8, 22, 23])
def test_a_long_gap_during_the_day_is_not_sleep(current):
    assert 3 <= pick_reset_hour(MORNING_AND_BEDTIME, current) <= 6


@pytest.mark.parametrize("current", [3, 22])
def test_night_workers_get_a_reset_after_their_shift(current):
    assert 8 <= pick_reset_hour(NIGHT_SHIFT, current) <= 11


def test_a_few_late_nights_do_not_make_a_night_worker():
    late = on_days([8, 25, 27, 29], [8, 26, 28, 30], [8, 23], [8, 23], [8, 24], [8, 23], [8, 24])
    assert pick_reset_hour(late, 4) < 8


def test_many_clicks_in_one_evening_count_once():
    one_late_night = on_days([25 + minute / 60 for minute in range(60)], *[[7.5]] * 8)
    assert pick_reset_hour(one_late_night, 22) in (3, 4)


def test_the_reset_stays_when_it_is_already_in_a_quiet_hour():
    assert pick_reset_hour(on_days(*[[9, 13, 20]] * 10), 2) == 2


def add_bedtime_use(user):
    midnight = get_utc_now().replace(hour=0, minute=0, second=0, microsecond=0)
    for days in range(1, 11):
        for hour in (1, 8):
            db.session.add(models.user_activity.UserActivity(
                user_id=user.id, timestamp=midnight - timedelta(days=days) + timedelta(hours=hour)))
    db.session.commit()


def test_a_reset_stuck_in_the_evening_recovers(user):
    add_bedtime_use(user)
    user.day_reset_hour = 22
    recalculate_user_reset_hour(user)
    assert 3 <= user.day_reset_hour <= 5


def save_profile(client, **fields):
    data = {"action": "update_profile", "first_name": "Sam", "last_name": "Test", "timezone": "UTC", **fields}
    assert client.post("/settings/", data=data).status_code == 302


def test_a_picked_hour_is_never_moved_until_automatic_is_back_on(user, login):
    client = login(user)
    add_bedtime_use(user)

    save_profile(client, day_reset_hour="22")
    recalculate_user_reset_hour(user)
    assert (user.day_reset_hour, user.day_reset_auto) == (22, False)

    save_profile(client, day_reset_hour="auto")
    assert (user.day_reset_hour, user.day_reset_auto) == (22, True)
    recalculate_user_reset_hour(user)
    assert user.day_reset_hour < 8


def test_settings_keep_a_time_zone_that_is_not_in_the_list(user, login):
    client = login(user)
    user.timezone = "Europe/Bratislava"
    db.session.commit()
    assert '<option value="Europe/Bratislava" selected>' in client.get("/settings/").text
