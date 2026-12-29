"""Business logic for habits.

Kairos counts the days someone showed up. It does not store, total or show the
days they did not, so no number here ever goes back to zero after a break.
"""

from collections import defaultdict
from dataclasses import dataclass, asdict
from datetime import timedelta

from sqlalchemy import func, or_

from personalhq.extensions import db
from personalhq.models.habits import Habit, HabitFrequency
from personalhq.models.habit_logs import HabitLog
from personalhq.services.time_service import get_logical_today

RHYTHM_DAYS = 28
FREE_HABITS = 3
DEFAULT_ICON = "target"


@dataclass
class Rhythm:
    """How often someone has shown up for one habit."""
    week: int = 0    # days in the last 7
    month: int = 0   # days in the last 28
    total: int = 0   # days ever

    @property
    def label(self) -> str:
        """What the pill says. Doing something today can only make this number go up."""
        if self.month:
            return f"{_days(self.month)} in the last 4 weeks"
        if self.total:
            return f"{_days(self.total)} so far"
        return "New"

    def to_dict(self) -> dict:
        return {**asdict(self), "label": self.label}


def _days(count: int) -> str:
    return f"{count} day{'s' if count != 1 else ''}"


def can_add_habit(user) -> bool:
    """The free plan has room for a few habits."""
    return user.access_level >= 2 or Habit.query.filter_by(user_id=user.id, is_active=True).count() < FREE_HABITS


def add_habit(user, name: str, **fields) -> Habit:
    """Adds a habit. A name is all it takes."""
    habit = Habit(**{
        "user_id": user.id, "name": name, "icon": DEFAULT_ICON,
        "frequency": HabitFrequency.DAILY, "target_count": 1, **fields
    })
    db.session.add(habit)
    db.session.commit()
    return habit


def log_count(log) -> int:
    """How much a log is worth. The small version is worth one."""
    if not log:
        return 0
    return max(log.progress, 1 if log.is_tiny else 0)


def showed_up(log) -> bool:
    """True if anything at all happened that day, including part of the target."""
    return log_count(log) > 0


def shown_up_filter():
    """The SQL version of showed_up(). Older releases stored a row for every missed day."""
    return or_(HabitLog.progress > 0, HabitLog.is_tiny.is_(True))


def current_count(habit, logs_by_date: dict, today) -> int:
    """Progress in the current cycle: today for daily habits, since Monday for weekly ones."""
    if habit.frequency == HabitFrequency.DAILY:
        return log_count(logs_by_date.get(today))
    monday = today - timedelta(days=today.weekday())
    return sum(log_count(log) for day, log in logs_by_date.items() if monday <= day <= today)


def get_habit_status(habit, logs_by_date: dict, today) -> str:
    """Returns COMPLETED or OPEN. There is no state for having missed something."""
    if habit.frequency == HabitFrequency.DAILY:
        log = logs_by_date.get(today)
        if log and log.is_tiny:
            return "COMPLETED"
    done = current_count(habit, logs_by_date, today) >= habit.target_count
    return "COMPLETED" if done else "OPEN"


def load_logs(habit_ids: list, since) -> dict:
    """Returns {habit_id: {date: HabitLog}} for days someone showed up, in one query."""
    result = {habit_id: {} for habit_id in habit_ids}
    if habit_ids:
        rows = HabitLog.query.filter(
            HabitLog.habit_id.in_(habit_ids),
            HabitLog.completed_date >= since,
            shown_up_filter()
        ).all()
        for log in rows:
            result[log.habit_id][log.completed_date] = log
    return result


def load_rhythms(habit_ids: list, today) -> dict:
    """Returns {habit_id: Rhythm} in one query."""
    rhythms = defaultdict(Rhythm)
    if habit_ids:
        def days_since(days):
            return func.count(HabitLog.id).filter(HabitLog.completed_date > today - timedelta(days=days))

        rows = db.session.query(
            HabitLog.habit_id, days_since(7), days_since(RHYTHM_DAYS), func.count(HabitLog.id)
        ).filter(
            HabitLog.habit_id.in_(habit_ids),
            HabitLog.completed_date <= today,
            shown_up_filter()
        ).group_by(HabitLog.habit_id).all()
        for habit_id, week, month, total in rows:
            rhythms[habit_id] = Rhythm(week, month, total)
    return rhythms


def get_or_create_log(habit, day) -> HabitLog:
    """Finds the log for a day, or starts an empty one."""
    log = HabitLog.query.filter_by(habit_id=habit.id, completed_date=day).first()
    if not log:
        log = HabitLog(
            habit_id=habit.id, completed_date=day,
            progress=0, is_tiny=False, target_at_time=habit.target_count
        )
        db.session.add(log)
    return log


def describe_habit(habit, log) -> dict:
    """The state of a habit after a change, for the frontend."""
    today = get_logical_today(habit.user)
    logs = load_logs([habit.id], today - timedelta(days=7))[habit.id]
    status = get_habit_status(habit, logs, today)
    return {
        "status": "success",
        "habit_status": status,
        "count": current_count(habit, logs, today),
        "progress": log.progress,
        "is_tiny": log.is_tiny,
        "target": habit.target_count,
        "rhythm": load_rhythms([habit.id], today)[habit.id].to_dict(),
        "identity": habit.identity.name if habit.identity else None,
        "ai_insight": habit.ai_celebration if status == "COMPLETED" else habit.ai_insight
    }
