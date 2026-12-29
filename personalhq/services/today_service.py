"""Decides what the dashboard suggests, and what it leaves alone."""

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta, timezone

from personalhq.extensions import db
from personalhq.models.focussessions import FocusSession, SessionStatus
from personalhq.models.habit_logs import HabitLog
from personalhq.models.habits import Habit, HabitFrequency
from personalhq.services.habit_service import (
    RHYTHM_DAYS, get_habit_status, load_logs, load_rhythms, shown_up_filter
)
from personalhq.services.time_service import get_logical_today, get_user_zone

DAY_SIZES = ("full", "light", "rest")
AWAY_DAYS = 3            # a gap this long gets a welcome back
UNFINISHED_DAYS = 14     # planned sessions can be picked up again for this long
MAX_SUGGESTIONS = 3
USUAL_TIME_SAMPLES = 4   # logs needed before a usual time means anything
USUAL_TIME_SPREAD = 0.6  # 0 is no pattern, 1 is the same minute every day


@dataclass
class Suggestion:
    """One thing to do next, and why this one."""
    title: str
    reason: str
    habit: Habit | None = None
    session: FocusSession | None = None


# ── DAY SIZE ──

def get_day_size(user, today) -> str:
    """A day size lasts for the day it was picked on. Every new day starts as a full one."""
    return user.day_size if user.day_size_on == today and user.day_size in DAY_SIZES else "full"


def set_day_size(user, size: str, today) -> None:
    if size in DAY_SIZES:
        user.day_size = size
        user.day_size_on = today


# ── COMING BACK ──

def note_visit(user) -> bool:
    """Records that someone is here, and remembers the gap if they were away. True if it changed anything."""
    today = get_logical_today(user)
    if user.last_active_on and user.last_active_on >= today:
        return False
    if user.last_active_on and (today - user.last_active_on).days >= AWAY_DAYS:
        user.away_since = user.last_active_on
    user.last_active_on = today
    user.nudges_unanswered = 0
    return True


def unfinished_sessions_query(user_id: int, today):
    """Planned sessions from the last two weeks that never started."""
    return FocusSession.query.filter(
        FocusSession.user_id == user_id,
        FocusSession.status == SessionStatus.NOT_STARTED,
        FocusSession.target_date < today,
        FocusSession.target_date >= today - timedelta(days=UNFINISHED_DAYS)
    ).order_by(FocusSession.target_date, FocusSession.queue_order)


def running_sessions_query(user_id: int, today):
    """Sessions under way. One that was started before the day rolled over is still the same session."""
    return FocusSession.query.filter(
        FocusSession.user_id == user_id,
        FocusSession.status.in_((SessionStatus.IN_PROGRESS, SessionStatus.PAUSED)),
        FocusSession.target_date >= today - timedelta(days=1)
    )


def open_sessions(user_id: int, today) -> list:
    """Everything the timer can show today: what is under way first, then what is planned."""
    planned = FocusSession.query.filter_by(
        user_id=user_id, target_date=today, status=SessionStatus.NOT_STARTED
    ).order_by(FocusSession.queue_order).all()
    running = running_sessions_query(user_id, today).order_by(FocusSession.id.desc()).all()
    running.sort(key=lambda s: s.status != SessionStatus.IN_PROGRESS)
    return running + planned


# ── ONE NEXT THING ──

def usual_minute(minutes: list) -> int | None:
    """The time of day a habit clusters around, or None if there is no cluster.

    Times go on a circle, so that 23:50 and 00:10 average to midnight and not to noon.
    """
    if len(minutes) < USUAL_TIME_SAMPLES:
        return None
    angles = [2 * math.pi * minute / 1440 for minute in minutes]
    x = sum(map(math.cos, angles)) / len(angles)
    y = sum(map(math.sin, angles)) / len(angles)
    if math.hypot(x, y) < USUAL_TIME_SPREAD:
        return None
    return round((math.atan2(y, x) % (2 * math.pi)) / (2 * math.pi) * 1440) % 1440


def load_usual_minutes(user, habit_ids: list, today) -> dict:
    """Returns {habit_id: minute of the day} for habits that have a usual time."""
    if not habit_ids:
        return {}
    zone = get_user_zone(user)
    logs = HabitLog.query.filter(
        HabitLog.habit_id.in_(habit_ids),
        HabitLog.completed_date >= today - timedelta(days=RHYTHM_DAYS * 2),
        HabitLog.logged_at.isnot(None),
        shown_up_filter()
    ).all()

    minutes = defaultdict(list)
    for log in logs:
        local = log.logged_at.replace(tzinfo=timezone.utc).astimezone(zone)
        # A log filled in on a later day says nothing about when the habit happened.
        if abs((local.date() - log.completed_date).days) <= 1:
            minutes[log.habit_id].append(local.hour * 60 + local.minute)

    usual = {habit_id: usual_minute(values) for habit_id, values in minutes.items()}
    return {habit_id: minute for habit_id, minute in usual.items() if minute is not None}


def find_paused(habits: list, logs: dict, today) -> set:
    """Daily habits done two or three days ago, but not since.

    "Never miss twice" from Atomic Habits: the first days of a gap are the easiest time to return.
    """
    paused = set()
    for habit in habits:
        days = [day for day in logs[habit.id] if day <= today]
        if habit.frequency == HabitFrequency.DAILY and days and 2 <= (today - max(days)).days <= 3:
            paused.add(habit.id)
    return paused


def suggest(habits: list, sessions: list, rhythms: dict, usual: dict, paused: set, day_size: str, minute_now: int) -> list:
    """Orders what is still open into at most three suggestions, best first.

    habits and sessions are the ones still open today. paused comes from find_paused().
    """
    if day_size == "rest":
        return []

    running = [s for s in sessions if s.status in (SessionStatus.IN_PROGRESS, SessionStatus.PAUSED)]
    planned = [s for s in sessions if s.status == SessionStatus.NOT_STARTED]

    def minutes_away(habit):
        gap = abs(usual[habit.id] - minute_now)
        return min(gap, 1440 - gap)

    now, later = [], []
    for habit in habits:
        (now if habit.id in usual and minutes_away(habit) <= 90 else later).append(habit)
    now.sort(key=minutes_away)
    later.sort(key=lambda h: (h.id not in paused, -rhythms[h.id].month, -rhythms[h.id].total, h.id))

    suggestions = [Suggestion(s.name, "You already started this.", session=s) for s in running]
    suggestions += [Suggestion(h.name, "You usually do this around now.", habit=h) for h in now]
    if day_size == "full":
        suggestions += [Suggestion(s.name, "You planned this for today.", session=s) for s in planned]
    for habit in later:
        rhythm = rhythms[habit.id]
        if habit.id in paused:
            reason = "You did this a few days ago. Today is a good day to pick it up again."
        elif rhythm.month:
            reason = "One of the things you come back to most."
        elif rhythm.total:
            reason = f"You have done this {rhythm.total} time{'s' if rhythm.total != 1 else ''}. It is still yours."
        else:
            reason = "A good place to start."
        suggestions.append(Suggestion(habit.name, reason, habit=habit))
    return suggestions[:MAX_SUGGESTIONS]


def suggest_for(user, minute_now: int) -> list:
    """Loads everything suggest() needs. Works outside a request, so the scheduler can use it."""
    today = get_logical_today(user)
    habits = Habit.query.filter_by(user_id=user.id, is_active=True).order_by(Habit.id).all()
    ids = [habit.id for habit in habits]
    logs = load_logs(ids, today - timedelta(days=7))
    sessions = open_sessions(user.id, today)
    return suggest(
        [h for h in habits if get_habit_status(h, logs[h.id], today) == "OPEN"],
        sessions, load_rhythms(ids, today), load_usual_minutes(user, ids, today), find_paused(habits, logs, today),
        get_day_size(user, today), minute_now
    )
