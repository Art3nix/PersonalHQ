"""The sample life that fills the public demo."""

import random
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import insert

from personalhq.extensions import db
from personalhq.models import (
    BrainDump, BucketExperience, CoreTheme, EmotionalValue, Experience, FocusSession, Habit, HabitLog,
    Identity, Journal, JournalEntry, JournalPrompt, Plan, Subscription, TimeBucket, User, UserActivity
)
from personalhq.models.focussessions import SessionStatus
from personalhq.models.habits import HabitFrequency
from personalhq.models.journals import JournalFrequency
from personalhq.services.time_service import get_logical_today, get_user_zone, get_utc_now

HISTORY_DAYS = 120

IDENTITIES = [
    ("Reader", "amber", "Always has a book on the go."),
    ("Runner", "emerald", "Moves most days, in any weather."),
    ("Writer", "sky", "Finishes what they draft."),
]

# name, icon, identity, usual hour (None is any time), how often it happens, how often it is the small version, target, fields
HABITS = [
    ("Read ten pages", "book-open", "Reader", 21, .62, .35, 1, {
        "tiny_version": "Read one page", "trigger": "After the kettle goes on",
        "craving": "I sleep better after a book than after my phone", "reward": "Tick off the chapter"}),
    ("Run or walk", "footprints", "Runner", 7, .45, .4, 1, {
        "tiny_version": "Shoes on, ten minutes", "trigger": "When the coffee is brewing",
        "craving": "A clear head before the first meeting", "reward": "A long shower"}),
    ("Write before noon", "pen-line", "Writer", 9, .5, .3, 1, {
        "tiny_version": "Write one sentence", "trigger": "When I sit down at my desk"}),
    ("Drink water", "droplet", None, None, .6, 0, 6, {"trigger": "Every time I stand up"}),
    ("Weekly money check", "wallet", None, 18, .75, 0, 1, {
        "tiny_version": "Open the banking app", "trigger": "Sunday after dinner",
        "frequency": HabitFrequency.WEEKLY}),
]

WORK = [("Draft chapter four", "Writer"), ("Client proposal", None), ("Plan the spring talk", "Writer")]

THOUGHTS = [
    ("Ask Marta about the lease", 1), ("Idea: open the talk with the story about the lost notebook", 5),
    ("Book the dentist", 20), ("Look up night trains to Vienna", 29), ("Birthday present for Dad: the good headlamp", 52),
    ("Repaint the balcony railing", 24 * 24), ("Learn to make ramen from scratch", 24 * 31),
]

# name, icon, color, frequency, description, prompts, entries as (days ago, prompt, text)
JOURNALS = [
    ("Evening pages", "moon", "indigo", JournalFrequency.DAILY, "A few lines before bed.", [
        "What went well today?", "What is still on your mind?", "Who made today better?"
    ], [
        (1, 0, "Chapter four finally has a shape. I cut the opening and it reads better without it. Walked home the long way and rang Mum."),
        (2, 1, "The proposal. I keep adding pages when the client asked for one. Tomorrow I cut it to one page and send it."),
        (5, 2, "Marta, who brought soup when I said I was behind. Note to self: do that for someone this month."),
        (6, 0, "Ran in the rain. Ten minutes, turned into forty. The small version keeps tricking me and I don’t mind."),
        (11, 1, "Slept badly and did very little. Read one page and went to bed. That still counts."),
        (13, 0, "Lunch with Dad. He told the story about the boat again and this time I wrote it down."),
        (19, 0, "Finished the book. Six weeks, with a gap in the middle, but finished."),
        (27, 2, "The librarian who remembered what I borrowed last time and had the next one ready."),
    ]),
    ("Weekly review", "calendar", "emerald", JournalFrequency.WEEKLY, "Half an hour on Sunday, with tea.", [
        "What moved forward this week?", "What will you say no to next week?"
    ], [
        (3, 0, "Two good mornings of writing and one lost to email. The mornings I start before opening the inbox are the ones that work."),
        (10, 1, "The extra workshop. It pays well, and it would eat the only free weekend before the trip."),
        (17, 0, "Quiet week. The money check took four minutes, which is less time than I spend avoiding it."),
    ]),
    ("Letters to myself", "mail", "amber", JournalFrequency.ON_DEMAND, "For the bigger questions.", [
        "What would you do with a free month?"
    ], [
        (34, 0, "Finish the draft in a cabin with bad reception. Swim every day. Come home before I am ready to."),
    ]),
]

THEMES = [("Travel", "sky"), ("Family", "rose"), ("Craft", "amber"), ("Health", "emerald")]
FEELINGS = ["Wonder", "Closeness", "Pride"]

# name, first and last age, experiences as (name, theme, feeling, details, done)
TIME_BUCKETS = [
    ("Building years", 28, 35, [
        ("See the northern lights", "Travel", "Wonder", "Tromsø in February, with Marta.", False),
        ("Take my parents to Lisbon", "Family", "Closeness", "While Dad still likes the hills.", False),
        ("Finish the novel", "Craft", "Pride", None, False),
        ("Run a half marathon", "Health", "Pride", "Did it in 2:04, in the rain.", True),
        ("Learn to sail", "Craft", "Wonder", None, True),
    ]),
    ("Roots", 36, 45, [
        ("Build the cabin", "Craft", "Pride", "Small, near water, with a good stove.", False),
        ("A summer by the sea with the whole family", "Family", "Closeness", None, False),
        ("Walk the Camino", "Travel", "Wonder", None, False),
    ]),
    ("Open water", 46, 60, [
        ("Sail the Adriatic", "Travel", "Wonder", "Split to Kotor, three weeks.", False),
        ("Teach a writing class", "Craft", "Pride", None, False),
    ]),
]


def create_demo_user(email: str, zone: str) -> User:
    """Creates a person with a few months of ordinary, uneven use of Kairos."""
    try:
        ZoneInfo(zone)
    except Exception:  # pylint: disable=broad-exception-caught
        zone = "UTC"

    now = get_utc_now()
    # Straight into the table, because the model hashes the password, and nobody signs in with this one
    db.session.execute(insert(User).values(
        email=email, first_name="Sam", last_name="Novak", password="-", last_login=now, timezone=zone,
        day_reset_hour=3, day_reset_auto=False, life_expectancy=85,
        date_of_birth=date(now.year - 31, 5, 15)
    ))
    user = User.query.filter_by(email=email).one()
    today = get_logical_today(user)
    user.last_active_on = today - timedelta(days=1)
    db.session.add(Subscription(
        user.id, Plan.query.filter_by(access_level=2).first().id, now - timedelta(days=HISTORY_DAYS), now + timedelta(days=30)
    ))

    pick = random.Random(7)  # the same days for everyone
    identities = {
        name: Identity(user_id=user.id, name=name, color=color, description=text) for name, color, text in IDENTITIES
    }
    db.session.add_all(identities.values())
    db.session.flush()

    _add_habits(user, today, identities, pick)
    _add_sessions(user, today, now, identities, pick)
    _add_writing(user, today, now)
    _add_time_buckets(user)
    db.session.commit()
    return user


def _at(user, day: date, hour: int, minute: int = 0) -> datetime:
    """A local time on that day, the way the database stores it."""
    local = datetime.combine(day, time(hour, minute), get_user_zone(user))
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _add_habits(user, today, identities, pick) -> None:
    for name, icon, identity, hour, chance, small, target, fields in HABITS:
        habit = Habit(
            user_id=user.id, name=name, icon=icon, target_count=target,
            identity_id=identities[identity].id if identity else None,
            created_at=_at(user, today - timedelta(days=HISTORY_DAYS), 9), **fields
        )
        db.session.add(habit)
        db.session.flush()
        step = 7 if habit.frequency == HabitFrequency.WEEKLY else 1
        first = (today.weekday() + 1) % 7 or 7 if step == 7 else 1  # the last Sunday
        for ago in range(first, HISTORY_DAYS, step):
            away = 46 <= ago <= 57  # nobody does it every day, and one longer gap is the point of Kairos
            if away or pick.random() > chance:
                continue
            day = today - timedelta(days=ago)
            db.session.add(HabitLog(
                habit_id=habit.id, completed_date=day, progress=target, target_at_time=target,
                is_tiny=pick.random() < small, logged_at=_at(user, day, hour or pick.randrange(24), pick.randrange(40))
            ))
        if target > 1:
            db.session.add(HabitLog(habit_id=habit.id, completed_date=today, progress=2, target_at_time=target))


def _add_sessions(user, today, now, identities, pick) -> None:
    def add(name, identity, day, minutes, order=0, **fields):
        db.session.add(FocusSession(
            user_id=user.id, name=name, target_date=day, target_duration_minutes=minutes, queue_order=order,
            identity_id=identities[identity].id if identity else None, total_paused_seconds=0, **fields
        ))

    for order, (name, identity, minutes) in enumerate([("Draft chapter four", "Writer", 50), ("Client proposal", None, 25)]):
        add(name, identity, today, minutes, order, status=SessionStatus.NOT_STARTED)
    add("Plan the spring talk", "Writer", today + timedelta(days=1), 45, status=SessionStatus.NOT_STARTED)

    for ago in range(1, 40):
        day = today - timedelta(days=ago)
        if day.weekday() > 4 or pick.random() > .7:
            continue
        for order in range(pick.choice([1, 1, 2])):
            name, identity = pick.choice(WORK)
            minutes = pick.choice([25, 45, 50, 90])
            start = _at(user, day, 9 + 3 * order, pick.randrange(50))
            add(name, identity, day, minutes, order, status=SessionStatus.FINISHED,
                start_time=start, end_time=min(start + timedelta(minutes=minutes), now))


def _add_writing(user, today, now) -> None:
    for content, hours in THOUGHTS:
        db.session.add(BrainDump(
            user_id=user.id, content=content, created_at=now - timedelta(hours=hours), processed=False
        ))
    for name, icon, color, frequency, description, questions, entries in JOURNALS:
        journal = Journal(
            user_id=user.id, name=name, icon=icon, color=color, frequency=frequency, description=description
        )
        journal.prompts = [JournalPrompt(text=question) for question in questions]
        db.session.add(journal)
        db.session.flush()
        for ago, question, content in entries:
            db.session.add(JournalEntry(
                journal_id=journal.id, prompt_id=journal.prompts[question].id, content=content,
                created_at=_at(user, today - timedelta(days=ago), 21, 5 + 7 * ago % 50)
            ))


def _add_time_buckets(user) -> None:
    themes = {name: CoreTheme(user_id=user.id, name=name, color=color) for name, color in THEMES}
    feelings = {name: EmotionalValue(user_id=user.id, name=name) for name in FEELINGS}
    db.session.add_all([*themes.values(), *feelings.values()])
    born = user.date_of_birth.year
    for name, first_age, last_age, experiences in TIME_BUCKETS:
        bucket = TimeBucket(
            user_id=user.id, name=name, theme="",
            start_date=date(born + first_age, 1, 1), end_date=date(born + last_age, 12, 31)
        )
        db.session.add(bucket)
        for title, theme, feeling, details, done in experiences:
            experience = Experience(
                name=title, details=details, is_completed=done,
                core_theme=themes[theme], emotional_value=feelings[feeling]
            )
            db.session.add(BucketExperience(bucket=bucket, experience=experience))


def delete_demo_user(user: User) -> None:
    # These two do not go along with the user
    experience_ids = [link.experience_id for bucket in user.time_buckets for link in bucket.experiences]
    UserActivity.query.filter_by(user_id=user.id).delete()
    db.session.delete(user)
    db.session.flush()
    Experience.query.filter(Experience.id.in_(experience_ids)).delete()
