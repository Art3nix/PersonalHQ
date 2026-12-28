"""The optional email nudge: one small thing, at an hour the user picked."""

from flask import current_app
from flask_mail import Message

from personalhq.extensions import db, mail
from personalhq.services.time_service import get_logical_today
from personalhq.services.today_service import get_day_size, suggest_for

MAX_UNANSWERED = 3  # After this many without a visit, it goes quiet until they come back


def send_nudge_if_due(user, local_now) -> bool:
    """Sends today's nudge if this is the hour for it. Returns True if it was sent."""
    if user.nudge_hour is None or user.nudge_hour != local_now.hour:
        return False
    if user.nudges_unanswered >= MAX_UNANSWERED:
        return False

    today = get_logical_today(user)
    if user.last_active_on and user.last_active_on >= today:
        return False
    if get_day_size(user, today) == "rest":
        return False

    suggestions = suggest_for(user, local_now.hour * 60 + local_now.minute)
    if not suggestions:
        return False

    # Counted before sending, so that a failing mail server cannot repeat it forever
    user.nudges_unanswered += 1
    db.session.commit()
    mail.send(build_nudge(user, suggestions[0], is_last=user.nudges_unanswered == MAX_UNANSWERED))
    return True


def build_nudge(user, suggestion, is_last: bool) -> Message:
    """Writes the email."""
    tiny = suggestion.habit.tiny_version if suggestion.habit else None
    lines = [f"Hi {user.first_name},", "", f"One small thing for today: {suggestion.title}."]
    if suggestion.habit and suggestion.habit.trigger:
        lines.append(f"Your cue: {suggestion.habit.trigger}")
    if tiny:
        lines.append(f"On a tight day, this counts too: {tiny}.")
    lines += ["", "Nothing has piled up, and nothing needs catching up on."]
    if is_last:
        lines += ["", "This is the last note for now. They start again when you next open Kairos."]

    base_url = current_app.config.get("APP_BASE_URL")
    if base_url:
        lines += ["", f"Open Kairos: {base_url}/dashboard/", f"Turn these off: {base_url}/settings/#nudge"]
    else:
        lines += ["", "You can turn these off in Settings."]
    return Message(subject="One small thing for today", recipients=[user.email], body="\n".join(lines))
