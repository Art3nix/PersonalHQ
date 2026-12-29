"""Module handling complex business logic for User accounts and settings."""

from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from personalhq.extensions import db
from personalhq.models.braindumps import BrainDump
from personalhq.models.journalentries import JournalEntry
from personalhq.models.user_activity import UserActivity
from personalhq.models.focussessions import FocusSession
from personalhq.models.habit_logs import HabitLog
from personalhq.services.time_service import get_user_zone

MIN_TIMESTAMPS = 10

# An automatic reset is always in the morning half of the clock. An evening hour can look quiet
# only because someone has not opened Kairos yet, and a reset there cuts their evening in two.
NIGHT_RESETS = range(0, 8)
MORNING_RESETS = range(8, 12)  # For people who work at night and sleep during the day
TYPICAL_RESET = 4

# How many different nights someone must be up in every stretch of the night to count as a night worker
MIN_NIGHTS_AWAKE = 3


def _days_active(local_times, start_hour, length):
    """On how many days there was any activity in the window. Ten clicks in one evening count once."""
    days = set()
    for moment in local_times:
        shifted = moment - timedelta(hours=start_hour)
        if shifted.hour < length:
            days.add(shifted.date())
    return len(days)


def pick_reset_hour(local_times, current_hour):
    """
    Picks the hour that best falls inside the user's sleep, from the local times they were active.

    The longest gap is not used, because it is often the day: someone who opens Kairos in the
    morning and before bed is away longer while awake than while asleep. So the night is assumed
    to be sleep, unless the user is regularly active all through it and quiet in the morning.
    """
    def activity_around(hour):
        return _days_active(local_times, hour - 3, 6)

    nights_awake = min(_days_active(local_times, start, 4) for start in range(0, 5))
    mornings_awake = min(_days_active(local_times, start, 4) for start in range(8, 12))
    works_nights = nights_awake >= MIN_NIGHTS_AWAKE and mornings_awake * 2 <= nights_awake

    candidates = MORNING_RESETS if works_nights else NIGHT_RESETS
    activity = {hour: activity_around(hour) for hour in candidates}
    quietest = min(activity.values())

    # Moving the reset is disruptive, so stay if the current hour is just as good
    if activity.get(current_hour) == quietest:
        return current_hour

    best = min(candidates, key=lambda hour: (activity[hour], abs(hour - TYPICAL_RESET)))

    # A one hour difference is noise
    if current_hour in candidates and abs(best - current_hour) < 2:
        return current_hour
    return best


def recalculate_user_reset_hour(user):
    """
    Moves day_reset_hour into the user's sleep, based on their activity over the last 14 days.
    Leaves it alone if the user picked the hour themselves.
    """
    if not user.day_reset_auto:
        return user.day_reset_hour

    user_zone = get_user_zone(user)

    now_utc = datetime.now(timezone.utc)
    two_weeks_ago_utc = now_utc - timedelta(days=14)
    naive_two_weeks_ago = two_weeks_ago_utc.replace(tzinfo=None)

    # Query all activity sources
    dumps = db.session.scalars(select(BrainDump.created_at).filter(BrainDump.user_id == user.id, BrainDump.created_at >= naive_two_weeks_ago)).all()
    journals = db.session.scalars(select(JournalEntry.created_at).filter(JournalEntry.journal.has(user_id=user.id), JournalEntry.created_at >= naive_two_weeks_ago)).all()
    page_views = db.session.scalars(select(UserActivity.timestamp).filter(UserActivity.user_id == user.id, UserActivity.timestamp >= naive_two_weeks_ago)).all()
    focus = db.session.scalars(select(FocusSession.start_time).filter(FocusSession.user_id == user.id, FocusSession.start_time >= naive_two_weeks_ago)).all()
    habits = db.session.scalars(select(HabitLog.logged_at).filter(HabitLog.habit.has(user_id=user.id), HabitLog.logged_at >= naive_two_weeks_ago)).all()

    # Combine everything into one master timeline
    all_utc_timestamps = dumps + journals + page_views + focus + habits
    
    # Remove any Nones just in case
    all_utc_timestamps = [dt for dt in all_utc_timestamps if dt is not None]

    if len(all_utc_timestamps) < MIN_TIMESTAMPS:
        return user.day_reset_hour

    local_times = [
        dt.replace(tzinfo=timezone.utc).astimezone(user_zone).replace(tzinfo=None) for dt in all_utc_timestamps
    ]
    reset_hour = pick_reset_hour(local_times, user.day_reset_hour)

    if reset_hour != user.day_reset_hour:
        user.day_reset_hour = reset_hour
        db.session.commit()

    return reset_hour

def cleanup_old_user_activity(days_to_keep: int = 30):
    """
    Performs a bulk-delete of UserActivity records older than the specified cutoff.
    Returns the number of deleted rows.
    """
    # Calculate the exact cutoff timestamp in pure UTC
    cutoff_date = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days_to_keep)
    
    # Execute a direct database-level deletion (extremely fast)
    deleted_count = db.session.query(UserActivity).filter(UserActivity.timestamp < cutoff_date).delete()
    db.session.commit()
    
    return deleted_count
