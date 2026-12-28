from datetime import timedelta

import pytest

from personalhq import models
from personalhq.extensions import db
from personalhq.models.journals import JournalFrequency
from personalhq.services.braindump_service import split_inbox
from personalhq.services.time_service import get_utc_now


def make_thought(user, content, days_old=0, **fields):
    thought = models.BrainDump(
        user_id=user.id, content=content, created_at=get_utc_now() - timedelta(days=days_old),
        **{"processed": False, **fields}
    )
    db.session.add(thought)
    db.session.commit()
    return thought


def make_journal(user, name):
    journal = models.Journal(
        user_id=user.id, name=name, icon="book", color="indigo", frequency=JournalFrequency.DAILY
    )
    db.session.add(journal)
    db.session.commit()
    return journal


def test_old_thoughts_step_aside_and_can_come_back(user, login):
    old = make_thought(user, "old", 20)
    make_thought(user, "new", 1)
    make_thought(user, "newest")
    make_thought(user, "dealt with", processed=True)
    fresh, faded = split_inbox(user.id)
    assert [t.content for t in fresh] == ["newest", "new"]
    assert faded == [old]
    login(user).post(f"/actions/braindumps/{old.id}/keep")
    assert split_inbox(user.id)[0][0] == old


def test_done_takes_it_out_of_the_inbox(user, other_user, login):
    mine, theirs = make_thought(user, "mine"), make_thought(other_user, "theirs")
    client = login(user)
    client.post(f"/actions/braindumps/{mine.id}/done")
    client.post(f"/actions/braindumps/{theirs.id}/done")
    assert split_inbox(user.id) == ([], [])
    assert split_inbox(other_user.id)[0] == [theirs]


def test_cannot_convert_into_someone_elses_journal(user, other_user, login):
    thought, journal = make_thought(user, "hello"), make_journal(other_user, "Private")
    login(user).post(f"/actions/braindumps/{thought.id}/convert", data={
        "convert_type": "journal", "journal_id": journal.id, "journal_content": "hello"
    })
    assert models.JournalEntry.query.count() == 0
    assert split_inbox(user.id)[0] == [thought]


def test_quick_entry_makes_a_journal_the_first_time(user, login):
    client = login(user)
    assert client.post("/actions/journals/quick", json={"content": " One line. "}).status_code == 201
    assert client.post("/actions/journals/quick", json={"content": "Another."}).status_code == 201
    journal = models.Journal.query.one()
    assert sorted(e.content for e in journal.entries) == ["Another.", "One line."]


def test_quick_entry_goes_to_the_journal_written_in_last(user, login):
    make_journal(user, "Unused")
    used = make_journal(user, "Used")
    db.session.add(models.JournalEntry(journal_id=used.id, content="Before"))
    db.session.commit()
    response = login(user).post("/actions/journals/quick", json={"content": "Now"})
    assert response.get_json()["journal"] == "Used"


def test_quick_entry_needs_pro(basic_user, login):
    assert login(basic_user).post("/actions/journals/quick", json={"content": "Hi"}).status_code == 403


def test_quick_entry_needs_something_to_say(user, login):
    assert login(user).post("/actions/journals/quick", json={"content": "  "}).status_code == 400


@pytest.mark.parametrize("hour, saved", [("8", 8), ("", None), ("99", None)])
def test_nudge_setting(user, login, hour, saved):
    user.nudge_hour = 5
    db.session.commit()
    login(user).post("/settings/", data={"action": "update_nudge", "nudge_hour": hour})
    assert user.nudge_hour == saved
