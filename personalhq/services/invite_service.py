"""One small question a day, from a feature that has been quiet.

Setup is spread out this way: instead of a form with ten fields up front, Kairos asks
for one thing at a time, once it is useful. Each question can be answered on the spot.
"""

from dataclasses import dataclass, field
from datetime import timedelta

from personalhq.extensions import db
from personalhq.models.braindumps import BrainDump
from personalhq.models.bucket_experience import BucketExperience
from personalhq.models.experiences import Experience
from personalhq.models.focussessions import FocusSession, SessionStatus
from personalhq.models.habit_logs import HabitLog
from personalhq.models.habits import Habit
from personalhq.models.identities import Identity
from personalhq.models.journalentries import JournalEntry
from personalhq.models.journals import Journal
from personalhq.models.timebuckets import TimeBucket
from personalhq.services import braindump_service, focus_service, journal_service
from personalhq.services.capture_service import CaptureError, capture
from personalhq.services.habit_service import shown_up_filter
from personalhq.services.time_service import get_logical_today, get_utc_now
from personalhq.services.today_service import unfinished_sessions_query

QUIET_DAYS = 7           # a feature nobody used for this long may ask something
JOURNAL_QUIET_DAYS = 3
SETTLED_THOUGHT_DAYS = 2  # a thought gets this long before Kairos asks about it
KNOWN_HABIT_LOGS = 3     # a habit has to be real before it gets questions
SUGGESTED_MINUTES = 25


@dataclass
class Invite:
    """A question that can be answered in place, by typing, by tapping, or both."""
    kind: str
    feature: str
    title: str
    note: str = ""
    item_id: int | None = None
    placeholder: str = ""      # set when it takes text
    button: str = "Save"
    choices: list = field(default_factory=list)  # (value, label)


# ── WHAT EACH FEATURE WOULD ASK ──

def _first_habit(user, today):
    if Habit.query.filter_by(user_id=user.id).first():
        return None
    return Invite("habit", "Habits", "What is one small thing you would like to do most days?",
                  "Only the name. The rest can wait.", placeholder="Read a few pages", button="Add it")


def _focus(user, today):
    recent = FocusSession.query.filter(
        FocusSession.user_id == user.id,
        FocusSession.target_date > today - timedelta(days=QUIET_DAYS),
        FocusSession.target_date <= today,
        db.or_(FocusSession.status != SessionStatus.NOT_STARTED, FocusSession.target_date == today)
    ).first()
    if recent:
        return None
    unfinished = unfinished_sessions_query(user.id, today).first()
    names = [unfinished.name] if unfinished else focus_service.recent_names(user.id, 1)
    if names:
        title = f"{SUGGESTED_MINUTES} minutes on “{names[0]}”?"
    else:
        title = f"What would {SUGGESTED_MINUTES} quiet minutes help with most?"
    return Invite("focus", "Deep Work", title, "Stop whenever you like. Whatever you do counts.",
                  item_id=unfinished.id if unfinished else None,
                  placeholder="" if names else "Anything, or leave it empty",
                  button="Start", choices=[] if not names else [(names[0], f"Start {SUGGESTED_MINUTES} minutes")])


def _journal(user, today):
    if user.access_level < 2:
        return None
    since = get_utc_now() - timedelta(days=JOURNAL_QUIET_DAYS)
    if JournalEntry.query.join(Journal).filter(Journal.user_id == user.id, JournalEntry.created_at >= since).first():
        return None
    journal = journal_service.last_used_journal(user.id)
    prompt = journal_service.get_active_prompt(user.id, journal) if journal else None
    return Invite("journal", "Journal", prompt.text if prompt else "What is worth remembering about today?",
                  "One line is an entry.", item_id=prompt.id if prompt else None, placeholder="One line...")


def _tiny_version(user, today):
    habit = Habit.query.join(HabitLog).filter(
        Habit.user_id == user.id, Habit.is_active.is_(True), Habit.tiny_version.is_(None), shown_up_filter()
    ).group_by(Habit.id).having(db.func.count(HabitLog.id) >= KNOWN_HABIT_LOGS).order_by(
        db.func.count(HabitLog.id).desc(), Habit.id
    ).first()
    if not habit:
        return None
    return Invite("tiny", "Habits", f"What is the smallest version of “{habit.name}” that still counts?",
                  "You can use it on tight days.", item_id=habit.id, placeholder="One page. Two minutes. Shoes on.")


def _inbox(user, today):
    fresh, _ = braindump_service.split_inbox(user.id)
    settled = [t for t in fresh if (t.kept_at or t.created_at) <= get_utc_now() - timedelta(days=SETTLED_THOUGHT_DAYS)]
    if settled:
        return Invite("thought", "Inbox", f"“{settled[-1].content}”", "You wrote this down a while ago. What now?",
                      item_id=settled[-1].id,
                      choices=[("focus", "Work on it now"), ("done", "Done or not needed"), ("keep", "Keep it")])
    week_ago = get_utc_now() - timedelta(days=QUIET_DAYS)
    if fresh or BrainDump.query.filter(BrainDump.user_id == user.id, BrainDump.created_at >= week_ago).first():
        return None
    return Invite("inbox", "Inbox", "What is taking up space in your head?",
                  "Write it down and let Kairos hold on to it.", placeholder="Anything at all")


def _identity(user, today):
    if user.access_level < 2:
        return None
    habit = Habit.query.join(HabitLog).filter(
        Habit.user_id == user.id, Habit.is_active.is_(True), Habit.identity_id.is_(None), shown_up_filter()
    ).group_by(Habit.id).having(db.func.count(HabitLog.id) >= KNOWN_HABIT_LOGS).order_by(Habit.id).first()
    if not habit:
        return None
    identities = Identity.query.filter_by(user_id=user.id).order_by(Identity.id).limit(5).all()
    return Invite("identity", "Identity", f"Who are you becoming when you do “{habit.name}”?",
                  "Each time you do it is a vote for that person.", item_id=habit.id,
                  placeholder="A reader, a calm parent...", choices=[(i.name, i.name) for i in identities])


def _life(user, today):
    """Weekends only. Nobody plans their life every day."""
    if user.access_level < 2 or today.weekday() < 5:
        return None
    waiting = Experience.query.join(BucketExperience).join(TimeBucket).filter(
        TimeBucket.user_id == user.id, TimeBucket.start_date <= today, TimeBucket.end_date >= today,
        Experience.is_completed.is_(False)
    ).order_by(Experience.id).all()
    if len(waiting) < 3:
        return Invite("life", "Time Buckets", "What would you hate to never have done?",
                      "One is enough. It goes on your life map.", placeholder="See the northern lights", button="Add it")
    experience = waiting[(today.toordinal() // 7) % len(waiting)]
    return Invite("experience", "Time Buckets", f"Is it time for “{experience.name}”?",
                  "The first step is usually a date and a price.", item_id=experience.id,
                  choices=[("plan", f"Plan it for {SUGGESTED_MINUTES} minutes"), ("done", "I have done this")])


ROTATION = (_focus, _journal, _tiny_version, _inbox, _identity)


def pick_invite(user, today) -> Invite | None:
    """Today's question. The rotation moves on every day, so no feature asks twice in a row while others wait."""
    if user.invite_closed_on == today:
        return None
    start = today.toordinal() % len(ROTATION)
    for ask in (_first_habit, _life, *ROTATION[start:], *ROTATION[:start]):
        invite = ask(user, today)
        if invite:
            return invite
    return None


# ── ANSWERS ──

def _own_habit(user, item_id):
    habit = db.session.get(Habit, item_id) if item_id else None
    if not habit or habit.user_id != user.id:
        raise CaptureError("That habit is gone.")
    return habit


def answer(user, kind: str, item_id: int | None, value: str) -> dict:
    """Carries out the answer. Returns what to say, and whether a timer was started."""
    value = str(value or "").strip()
    if not value and kind != "focus":
        raise CaptureError("Write something first.")

    message, started = "Saved.", False
    if kind in ("habit", "inbox", "life"):
        message = capture(user, value, kind) + "."
    elif kind == "focus":
        planned = db.session.get(FocusSession, item_id) if item_id else None
        if planned and planned.user_id == user.id and planned.status == SessionStatus.NOT_STARTED:
            focus_service.update_details(planned, minutes=SUGGESTED_MINUTES)
            focus_service.resume_session(planned.id)
        else:
            focus_service.start_now(user, value, SUGGESTED_MINUTES)
        started = True
    elif kind == "journal":
        if user.access_level < 2:
            raise CaptureError("Journals are part of Pro.")
        entry = journal_service.save_quick_entry(user.id, value, item_id)
        message = f"Saved to {entry.journal.name}."
    elif kind == "tiny":
        _own_habit(user, item_id).tiny_version = " ".join(value.split())[:150]
        message = "Saved. That counts from now on."
    elif kind == "identity":
        if user.access_level < 2:
            raise CaptureError("Identities are part of Pro.")
        habit, name = _own_habit(user, item_id), " ".join(value.split())
        identity = next((i for i in Identity.query.filter_by(user_id=user.id) if i.name.lower() == name.lower()), None)
        habit.identity = identity or Identity(user_id=user.id, name=name, color="indigo")
        message = f"“{habit.name}” is now a vote for {habit.identity.name}."
    elif kind == "thought":
        thought = db.session.get(BrainDump, item_id) if item_id else None
        if not thought or thought.user_id != user.id:
            raise CaptureError("That thought is gone.")
        if value == "keep":
            thought.kept_at = get_utc_now()
            message = "Kept."
        else:
            thought.processed = True
            message = "One less thing to carry."
            if value == "focus":
                focus_service.start_now(user, thought.content)
                started = True
    elif kind == "experience":
        experience = db.session.get(Experience, item_id) if item_id else None
        if not experience or not any(link.bucket.user_id == user.id for link in experience.buckets):
            raise CaptureError("That experience is gone.")
        if value == "done":
            experience.is_completed = True
            message = "That one is yours for good."
        else:
            focus_service.start_now(user, f"Plan: {experience.name}", SUGGESTED_MINUTES)
            started = True
    else:
        raise CaptureError("There is no such question.")

    close(user)
    return {"message": message, "started": started}


def close(user) -> None:
    """No more questions today."""
    user.invite_closed_on = get_logical_today(user)
    db.session.commit()
