"""Module handling the business logic for Deep Work focus sessions."""

from datetime import timedelta
from statistics import median

from sqlalchemy import func
from personalhq.extensions import db
from personalhq.models.focussessions import FocusSession, SessionStatus
from personalhq.models.users import User
from personalhq.services.time_service import get_utc_now, get_logical_today
from personalhq.services.today_service import running_sessions_query, unfinished_sessions_query

DEFAULT_NAME = "Deep work"       # What a session is called until someone says otherwise
DEFAULT_MINUTES = 25
MAX_MINUTES = 720
LEFT_RUNNING_SECONDS = 3 * 3600  # Running this far past its target means someone forgot to stop it


def clamp_minutes(value, default: int = DEFAULT_MINUTES) -> int:
    """Turns anything a browser can send into a sensible number of minutes."""
    try:
        return min(max(int(value), 1), MAX_MINUTES)
    except (TypeError, ValueError, OverflowError):
        return default


def clean_name(name) -> str:
    """One line, or the default name if there is nothing to use."""
    return " ".join(str(name or "").split()) or DEFAULT_NAME


def usual_minutes(user_id: int) -> int:
    """How long this person tends to go, so that nobody has to pick a duration."""
    rows = db.session.query(FocusSession.target_duration_minutes).filter_by(
        user_id=user_id, status=SessionStatus.FINISHED
    ).order_by(FocusSession.target_date.desc(), FocusSession.id.desc()).limit(10).all()
    if not rows:
        return DEFAULT_MINUTES
    return min(max(5 * round(median(minutes for (minutes,) in rows) / 5), 10), 120)


def recent_names(user_id: int, limit: int = 3) -> list:
    """What they worked on lately, for picking up again in one tap."""
    rows = db.session.query(FocusSession.name).filter(
        FocusSession.user_id == user_id,
        FocusSession.status == SessionStatus.FINISHED,
        FocusSession.name != DEFAULT_NAME
    ).order_by(FocusSession.target_date.desc(), FocusSession.id.desc()).limit(30).all()
    return list(dict.fromkeys(name for (name,) in rows))[:limit]


def usual_identity(user_id: int, name: str):
    """The identity this work was linked to last time."""
    row = db.session.query(FocusSession.identity_id).filter(
        FocusSession.user_id == user_id,
        FocusSession.identity_id.isnot(None),
        func.lower(FocusSession.name) == name.lower()
    ).order_by(FocusSession.id.desc()).first()
    return row[0] if row else None


def add_session(user, name=None, minutes=None, day=None, identity_id=None, **fields) -> FocusSession:
    """Adds a session to the end of a day. Everything it is not told, it fills in. Does not commit."""
    day = day or get_logical_today(user)
    name = clean_name(name)
    last = db.session.query(func.max(FocusSession.queue_order)).filter_by(
        user_id=user.id, target_date=day
    ).scalar() or 0
    if user.access_level < 2:
        identity_id = None
    elif identity_id is None:
        identity_id = usual_identity(user.id, name)
    session = FocusSession(**{
        "user_id": user.id, "name": name, "target_date": day, "identity_id": identity_id,
        "target_duration_minutes": clamp_minutes(minutes, usual_minutes(user.id)),
        "status": SessionStatus.NOT_STARTED, "queue_order": last + 1, "total_paused_seconds": 0, **fields
    })
    db.session.add(session)
    return session


def pause_running(user_id: int) -> None:
    """Only one timer runs at a time. Does not commit."""
    for session in FocusSession.query.filter_by(user_id=user_id, status=SessionStatus.IN_PROGRESS):
        session.status = SessionStatus.PAUSED
        session.last_paused_tick = get_utc_now()


def start_now(user, name=None, minutes=None, identity_id=None) -> FocusSession:
    """Starts a timer straight away. Without a name, it goes on with one that is already open."""
    if not str(name or "").strip():
        running = running_sessions_query(user.id, get_logical_today(user)).order_by(FocusSession.id.desc()).first()
        if running:
            resume_session(running.id)
            return running
    pause_running(user.id)
    session = add_session(
        user, name, minutes, identity_id=identity_id, status=SessionStatus.IN_PROGRESS, start_time=get_utc_now()
    )
    db.session.commit()
    return session


def log_past(user, minutes, name=None) -> FocusSession:
    """Records work that happened without the timer. It counts just as much."""
    minutes = clamp_minutes(minutes)
    now = get_utc_now()
    session = add_session(
        user, name, minutes, status=SessionStatus.FINISHED,
        start_time=now - timedelta(minutes=minutes), end_time=now
    )
    db.session.commit()
    return session


def clear_session(session, planned=None) -> None:
    """Forgets the time. A session that was planned or named stays; an empty one goes.

    Stopping replaced the planned minutes with the real ones, so planned puts them back.
    """
    if session.name == DEFAULT_NAME:
        db.session.delete(session)
        db.session.commit()
    else:
        session.target_duration_minutes = clamp_minutes(planned, session.target_duration_minutes)
        discard_session(session.id)


def finish_session(session) -> dict | None:
    """Stops the timer and records the time, without asking anything. None if it was not running."""
    if session.status not in (SessionStatus.IN_PROGRESS, SessionStatus.PAUSED):
        return None
    planned = session.target_duration_minutes
    elapsed = get_session_time_data(session.id)["elapsed_seconds"]
    if elapsed < 60:
        clear_session(session)
        return {"counted": False}

    left_running = session.status == SessionStatus.IN_PROGRESS and elapsed > planned * 60 + LEFT_RUNNING_SECONDS
    minutes = planned if left_running else clamp_minutes(round(elapsed / 60))
    if session.status == SessionStatus.IN_PROGRESS:
        session.last_paused_tick = get_utc_now()
    session.status = SessionStatus.FINISHED
    session.end_time = get_utc_now()
    session.target_duration_minutes = minutes
    db.session.commit()
    return {
        "counted": True, "minutes": minutes, "planned": planned, "left_running": left_running,
        "name": "" if session.name == DEFAULT_NAME else session.name
    }


def reopen_session(session, planned) -> bool:
    """Goes on with a session that was just stopped. The time since then counts as a pause."""
    if session.status != SessionStatus.FINISHED or not session.last_paused_tick or not session.start_time:
        return False
    session.status = SessionStatus.PAUSED
    session.end_time = None
    session.target_duration_minutes = clamp_minutes(planned, session.target_duration_minutes)
    db.session.commit()
    return resume_session(session.id)


def update_details(session, name=None, minutes=None) -> None:
    """Changes only what it is given."""
    if name is not None:
        session.name = clean_name(name)
        if session.identity_id is None and session.user.access_level >= 2:
            session.identity_id = usual_identity(session.user_id, session.name)
    if minutes is not None:
        session.target_duration_minutes = clamp_minutes(minutes, session.target_duration_minutes)
    db.session.commit()


def pause_session(session_id: int) -> bool:
    """Transitions session to PAUSED and records the exact tick."""
    session = db.session.get(FocusSession, session_id)
    if not session:
        return False
    if session.status == SessionStatus.IN_PROGRESS:
        session.status = SessionStatus.PAUSED
        session.last_paused_tick = get_utc_now()
        db.session.commit()
        return True
    return False

def resume_session(session_id: int) -> bool:
    """Calculates pause duration, adds to the total, and resumes IN_PROGRESS."""
    session = db.session.get(FocusSession, session_id)

    # FIXED: null check first before accessing .status
    if not session:
        return False

    # Handle the very first start
    if session.status == SessionStatus.NOT_STARTED:
        pause_running(session.user_id)
        session.target_date = get_logical_today(session.user)
        session.status = SessionStatus.IN_PROGRESS
        session.start_time = get_utc_now()
        db.session.commit()
        return True

    # Handle resuming from a pause
    if session.status == SessionStatus.PAUSED:
        pause_running(session.user_id)
        pause_delta = (get_utc_now() - session.last_paused_tick).total_seconds()
        current_total = session.total_paused_seconds or 0
        session.total_paused_seconds = current_total + int(pause_delta)
        session.status = SessionStatus.IN_PROGRESS
        session.last_paused_tick = None
        db.session.commit()
        return True
    return False

def discard_session(session_id: int) -> bool:
    """Wipes the progress of a session but keeps it in the planner."""
    session = db.session.get(FocusSession, session_id)
    if not session:
        return False

    session.status = SessionStatus.NOT_STARTED
    session.start_time = None
    session.end_time = None
    session.total_paused_seconds = 0
    session.last_paused_tick = None
    db.session.commit()
    return True

def get_session_time_data(session_id: int) -> dict:
    """Calculates the true server-side elapsed time for the frontend timer."""
    session = db.session.get(FocusSession, session_id)
    if not session:
        return None

    now = get_utc_now()
    total_paused = session.total_paused_seconds or 0

    if session.status == SessionStatus.IN_PROGRESS:
        elapsed = (now - session.start_time).total_seconds() - total_paused
        can_end = True
    elif session.status == SessionStatus.PAUSED:
        elapsed = (session.last_paused_tick - session.start_time).total_seconds() - total_paused
        can_end = True
    elif session.status == SessionStatus.FINISHED:
        # Return finished session data
        if session.end_time and session.start_time:
            total_paused = session.total_paused_seconds or 0
            elapsed = (session.end_time - session.start_time).total_seconds() - total_paused
        else:
            elapsed = session.target_duration_minutes * 60
        can_end = False
    else:
        elapsed = 0
        can_end = False

    return {
        "elapsed_seconds": max(0, int(elapsed)),
        "target_seconds": session.target_duration_minutes * 60,
        "status": session.status.value,
        "can_end": can_end
    }

def carry_over_sessions(user_id: int) -> int:
    """Moves planned sessions that never started, from any of the last two weeks, to today."""
    today = get_logical_today(db.session.get(User, user_id))
    unfinished = unfinished_sessions_query(user_id, today).all()

    if not unfinished:
        return 0

    # Find next queue_order for today
    max_order = db.session.query(func.max(FocusSession.queue_order)).filter_by(
        user_id=user_id, target_date=today
    ).scalar() or 0

    for i, session in enumerate(unfinished):
        session.target_date = today
        session.queue_order = max_order + i + 1

    db.session.commit()
    return len(unfinished)


def settle_forgotten(user_id: int, today) -> None:
    """Closes timers that were left running for days, so that the work they stand for is not lost."""
    for session in FocusSession.query.filter(
        FocusSession.user_id == user_id,
        FocusSession.status == SessionStatus.IN_PROGRESS,
        FocusSession.target_date < today - timedelta(days=1)
    ).all():
        finish_session(session)
