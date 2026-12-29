"""HTML View routes for the Inbox/BrainDumps."""

from flask import Blueprint, render_template, current_app
from flask_login import login_required, current_user
from personalhq.models.timebuckets import TimeBucket
from personalhq.models.identities import Identity
from personalhq.models.journals import Journal
from personalhq.models.dailynotes import DailyNote
from personalhq.services.braindump_service import FADE_DAYS, split_inbox
from personalhq.services.time_service import get_logical_today, utc_to_local

braindumps_view_bp = Blueprint('braindumps_view', __name__, url_prefix='/inbox')

@braindumps_view_bp.app_context_processor
def inject_time_utilities():
    return dict(utc_to_local=utc_to_local)

@braindumps_view_bp.route('/')
@login_required
def index():
    """Renders the Inbox triage page."""
    braindumps, faded = split_inbox(current_user.id)
    buckets = TimeBucket.query.filter_by(user_id=current_user.id).order_by(TimeBucket.start_date.asc()).all()
    identities = Identity.query.filter_by(user_id=current_user.id).all()
    journals = Journal.query.filter_by(user_id=current_user.id).all()

    # ==========================================
    # AI COACH CONTEXT (PRO TIER ONLY)
    # ==========================================
    daily_note = DailyNote.query.filter_by(user_id=current_user.id, logical_date=get_logical_today(current_user)).first()

    # Default to None for Basic users
    ai_inbox_subtitle = None
    ai_empty_state = None
    ai_inbox_overload = None

    if current_user.access_level >= 2:
        # Fetch from DB (Mapping to the names we set in the model)
        ai_inbox_overload = daily_note.ai_inbox_overload if daily_note else None
        ai_inbox_subtitle = daily_note.ai_inbox_subtitle if daily_note else None
        ai_empty_state = daily_note.ai_braindump_empty_state if daily_note else None

        if current_app.config.get('TEST_AI_NUDGES') is True:
            # 1. Overload Warning (Triggers if > 30 dumps, or force it for testing)
            if len(braindumps) > 30:
                ai_inbox_overload = f"There are {len(braindumps)} thoughts here. Pick one. The rest will fade on their own."
            else:
                ai_inbox_subtitle = "Take one if you feel like it. The rest can wait or fade."
                
            # 2. Empty State
            ai_empty_state = "Nothing here. Drop a thought in whenever one shows up."

            # 3. Item-Specific Notes
            for dump in braindumps:
                word_count = len(dump.content.split())
                if word_count < 4:
                    dump.ai_insight = "This is a bit vague. Is this a project, a task, or just a passing thought?"
                elif "?" in dump.content:
                    dump.ai_insight = "Sounds like an open loop. Convert this to a Deep Work session to research it, or discard it if it doesn't matter."
                else:
                    dump.ai_insight = None
    else:
        # Ensure Basic users don't see stray insights loaded onto the thought objects
        for dump in braindumps:
            dump.ai_insight = None
    # ==========================================

    return render_template(
        'braindumps/inbox.html',
        braindumps=braindumps,
        dump_count=len(braindumps),
        faded=faded,
        fade_days=FADE_DAYS,
        today=get_logical_today(current_user),
        buckets=buckets,
        identities=identities,
        journals=journals,
        ai_inbox_overload=ai_inbox_overload,
        ai_inbox_subtitle=ai_inbox_subtitle,
        ai_empty_state=ai_empty_state
    )
