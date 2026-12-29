import re

import pytest

from personalhq.services.ai_service import build_database_snapshot
from personalhq.services.time_service import get_logical_today

PAGES = ["/dashboard/", "/habits/", "/habits/calendar", "/inbox/", "/focus-planner/", "/journals/", "/settings/", "/identity/", "/life/"]


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("plan", ["user", "basic_user"])
def test_page_renders_empty_and_with_habits(request, plan, path, login, make_habit):
    user = request.getfixturevalue(plan)
    client = login(user)
    expected = client.get(path).status_code
    assert expected in (200, 302)
    make_habit(user, name="Tom's \"new\"\nhabit", days_ago=[1, 2], tiny_version="It's one page")
    assert client.get(path).status_code == expected


def test_landing_page_does_not_promise_streaks(app):
    html = app.test_client().get("/").get_data(as_text=True)
    assert "streak drops to zero" not in html


@pytest.mark.parametrize("path", ["/dashboard/", "/habits/", "/habits/calendar"])
def test_no_streaks_after_a_long_gap(user, login, make_habit, path):
    make_habit(user, days_ago=[30, 31, 32])
    html = login(user).get(path).get_data(as_text=True)
    assert not re.search(r"streak|at risk|perfect days|consistency score", html, re.IGNORECASE)


def test_the_coach_is_only_told_about_days_that_happened(user, make_habit):
    make_habit(user, days_ago=[1, 5])
    snapshot = str(build_database_snapshot(user, get_logical_today(user)))
    assert "❌" not in snapshot
    assert snapshot.count("Showed up on") == 1
