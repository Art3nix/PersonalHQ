"""Business logic for the Brain Dump / Inbox feature."""

from datetime import timedelta

from personalhq.extensions import db
from personalhq.models.braindumps import BrainDump
from personalhq.services.time_service import get_utc_now, utc_to_local

FADE_DAYS = 14


def save_thought(user_id: int, content: str) -> dict:
    """Saves a new thought to the Brain Dump inbox with correct local timestamp."""
    if not content or not content.strip():
        return {"error": "Content cannot be empty."}

    new_dump = BrainDump(
        user_id=user_id,
        content=content.strip(),
        created_at=get_utc_now(),
        processed=False
    )
    db.session.add(new_dump)
    db.session.commit()

    return {
        "id": new_dump.id,
        "content": new_dump.content,
        "created_at": utc_to_local(new_dump.created_at).strftime('%b %d, %H:%M')
    }


def split_inbox(user_id: int) -> tuple[list, list]:
    """Returns (fresh, faded) thoughts, newest first.

    A thought nobody touched for FADE_DAYS steps out of the way. It is never deleted for them.
    """
    cutoff = get_utc_now() - timedelta(days=FADE_DAYS)
    thoughts = BrainDump.query.filter(
        BrainDump.user_id == user_id,
        BrainDump.processed.isnot(True)
    ).all()
    thoughts.sort(key=lambda t: t.kept_at or t.created_at, reverse=True)
    fresh = [t for t in thoughts if (t.kept_at or t.created_at) >= cutoff]
    return fresh, thoughts[len(fresh):]
