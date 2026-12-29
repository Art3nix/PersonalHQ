"""Turns one line of text into whatever it should be.

Every feature can be fed this way. The words come first, everything else gets a
default that can be changed later on the page of the feature itself.
"""

from datetime import timedelta

from personalhq.extensions import db
from personalhq.models.bucket_experience import BucketExperience
from personalhq.models.experiences import Experience
from personalhq.models.timebuckets import TimeBucket
from personalhq.services import braindump_service, focus_service, habit_service, journal_service
from personalhq.services.time_service import get_logical_today

PRO_TARGETS = ("journal", "life")


class CaptureError(Exception):
    """Something the user should read. Nothing was saved."""


def capture(user, text, target: str) -> str:
    """Saves the text as the target and returns what to tell the user."""
    text = str(text or "").strip()
    line = " ".join(text.split())
    if not line:
        raise CaptureError("Write something first.")
    if target in PRO_TARGETS and user.access_level < 2:
        raise CaptureError("Journals and Time Buckets are part of Pro.")

    if target == "inbox":
        braindump_service.save_thought(user.id, text)
        return "Saved to your inbox"
    if target == "focus":
        focus_service.start_now(user, line)
        return "Timer started"
    if target == "journal":
        entry = journal_service.save_quick_entry(user.id, text)
        return f"Saved to {entry.journal.name}"
    if target == "habit":
        if not habit_service.can_add_habit(user):
            raise CaptureError(f"The free plan holds {habit_service.FREE_HABITS} habits. Archive one to make room.")
        habit_service.add_habit(user, line)
        return "Added to your habits"
    if target == "life":
        experience = add_experience(user, line)
        return f"Added to {experience.buckets[0].bucket.name}"
    raise CaptureError("There is no such place.")


def current_bucket(user, today):
    """The time bucket someone is in now, or else the next one."""
    return TimeBucket.query.filter(
        TimeBucket.user_id == user.id, TimeBucket.end_date >= today
    ).order_by(TimeBucket.start_date).first()


def add_experience(user, name: str, bucket=None, **fields) -> Experience:
    """Adds an experience. The first one ever makes its own time bucket."""
    today = get_logical_today(user)
    bucket = bucket or current_bucket(user, today)
    if not bucket:
        bucket = TimeBucket(
            user_id=user.id, name="The next five years", theme="",
            start_date=today, end_date=today + timedelta(days=5 * 365)
        )
        db.session.add(bucket)
    experience = Experience(name=name, **fields)
    db.session.add(BucketExperience(bucket=bucket, experience=experience))
    db.session.commit()
    return experience
