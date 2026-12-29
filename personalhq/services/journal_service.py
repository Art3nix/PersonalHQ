"""Module handling the business logic for Journals."""

import random
from personalhq.models.users import User
from personalhq.models.journals import Journal, JournalFrequency
from personalhq.models.journalentries import JournalEntry
from personalhq.services.time_service import get_logical_today
from personalhq.extensions import db

def get_active_prompt(user_id: int, journal):
    """
    Determines which JournalPrompt to display based on the journal's 
    rotation frequency and the current date.
    """
    if not journal.prompts:
        return None

    count = len(journal.prompts)
    today = get_logical_today(db.session.get(User, user_id))

    # Calculate a deterministic index based on the frequency
    if journal.frequency == JournalFrequency.DAILY:
        # toordinal() returns an integer representing the day since Jan 1, 1 AD
        index = today.toordinal() % count

    elif journal.frequency == JournalFrequency.WEEKLY:
        # isocalendar()[1] returns the current week number of the year
        index = today.isocalendar()[1] % count

    elif journal.frequency == JournalFrequency.MONTHLY:
        # Create an absolute month integer to ensure smooth year-over-year rollover
        absolute_month = (today.year * 12) + today.month
        index = absolute_month % count

    elif journal.frequency == JournalFrequency.YEARLY:
        index = today.year % count

    elif journal.frequency == JournalFrequency.ON_DEMAND:
        # Pick a new random prompt every single time the page loads
        index = random.randint(0, count - 1)

    else:
        index = 0

    # Return the specific JournalPrompt model
    return journal.prompts[index]

def last_used_journal(user_id: int):
    """The journal that was written in last, or any journal, or None."""
    return Journal.query.filter_by(user_id=user_id).outerjoin(JournalEntry).order_by(
        JournalEntry.created_at.desc().nullslast(), Journal.id
    ).first()

def save_quick_entry(user_id: int, content: str, prompt_id: int | None = None) -> JournalEntry:
    """Saves a line without asking where it goes.

    It lands in the journal that was written in last. The first one ever creates a journal.
    """
    journal = last_used_journal(user_id)
    if not journal:
        journal = Journal(user_id=user_id, name="Journal", icon="book-open", color="indigo",
                          frequency=JournalFrequency.ON_DEMAND)
        db.session.add(journal)
        db.session.flush()

    if prompt_id not in [prompt.id for prompt in journal.prompts]:
        prompt_id = None
    entry = JournalEntry(journal_id=journal.id, content=content.strip(), prompt_id=prompt_id)
    db.session.add(entry)
    db.session.commit()
    return entry
