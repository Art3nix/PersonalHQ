"""API routes for handling BrainDump data actions."""

from datetime import datetime
from flask import Blueprint, redirect, url_for, jsonify, request, flash
from flask_login import login_required, current_user
from sqlalchemy import func
from personalhq.extensions import db
from personalhq.services import braindump_service
from personalhq.models.braindumps import BrainDump
from personalhq.models.focussessions import FocusSession, SessionStatus
from personalhq.models.experiences import Experience
from personalhq.models.bucket_experience import BucketExperience
from personalhq.models.journalentries import JournalEntry
from personalhq.models.journals import Journal
from personalhq.models.timebuckets import TimeBucket
from personalhq.services.time_service import get_logical_today, get_utc_now

braindumps_api_bp = Blueprint('braindumps_api', __name__, url_prefix='/actions/braindumps')

@braindumps_api_bp.route('/catch', methods=['POST'])
@login_required
def catch_thought():
    """Endpoint to receive and save a thought from the dashboard."""
    data = request.get_json() or {}
    content = data.get('content')

    if not content:
        return jsonify({"status": "error", "message": "No content provided."}), 400

    result = braindump_service.save_thought(current_user.id, content)

    if "error" in result:
        return jsonify({"status": "error", "message": result["error"]}), 400

    # Inject the success flag the Javascript is demanding
    result["status"] = "success"

    return jsonify(result), 201

@braindumps_api_bp.route('/<int:dump_id>/edit', methods=['POST'])
@login_required
def edit_dump(dump_id):
    """Updates the raw text of a thought in the Inbox."""
    dump = db.session.get(BrainDump, dump_id)
    if not dump or dump.user_id != current_user.id:
        return redirect(url_for('braindumps_view.index'))

    content = request.form.get('content')
    if content:
        dump.content = content.strip()
        db.session.commit()

    return redirect(url_for('braindumps_view.index'))

@braindumps_api_bp.route('/<int:dump_id>/delete', methods=['POST'])
@login_required
def delete_dump(dump_id):
    """Deletes a processed thought from the Inbox."""
    dump = db.session.get(BrainDump, dump_id)
    if dump and dump.user_id == current_user.id:
        db.session.delete(dump)
        db.session.commit()

    return redirect(url_for('braindumps_view.index'))

@braindumps_api_bp.route('/<int:dump_id>/done', methods=['POST'])
@login_required
def finish_dump(dump_id):
    """Marks a thought as dealt with. It does not have to become anything else first."""
    dump = db.session.get(BrainDump, dump_id)
    if dump and dump.user_id == current_user.id:
        dump.processed = True
        db.session.commit()
        flash('Done.', 'success')

    return redirect(url_for('braindumps_view.index'))

@braindumps_api_bp.route('/<int:dump_id>/keep', methods=['POST'])
@login_required
def keep_dump(dump_id):
    """Brings a faded thought back to the top of the inbox."""
    dump = db.session.get(BrainDump, dump_id)
    if dump and dump.user_id == current_user.id:
        dump.kept_at = get_utc_now()
        db.session.commit()

    return redirect(url_for('braindumps_view.index'))

@braindumps_api_bp.route('/<int:dump_id>/convert', methods=['POST'])
@login_required
def convert_dump(dump_id):
    """Converts a BrainDump into a Focus Session or an Experience, then deletes the dump."""
    dump = db.session.get(BrainDump, dump_id)
    if not dump or dump.user_id != current_user.id:
        return redirect(url_for('braindumps_view.index'))

    convert_type = request.form.get('convert_type') # 'focus' or 'experience'
    name = request.form.get('name')

    # ---------------------------------------------------------
    # THE SECURITY LOCK: Block Tier 1 users from Tier 2 features
    # ---------------------------------------------------------
    if convert_type in ['experience', 'journal'] and current_user.access_level < 2:
        flash("Converting to Time Buckets and Journals requires a Pro subscription.", "info")
        return redirect(url_for('braindumps_view.index'))
    # ---------------------------------------------------------

    if convert_type == 'focus':
        target_date_str = request.form.get('target_date')
        duration = request.form.get('target_duration_minutes', type=int)

        # Default to today if no date provided
        target_date = datetime.strptime(target_date_str, '%Y-%m-%d').date() if target_date_str else get_logical_today(current_user)

        # Calculate queue order
        max_order = db.session.query(func.max(FocusSession.queue_order)).filter_by(
            user_id=current_user.id, target_date=target_date
        ).scalar() or 0

        # ---------------------------------------------------------
        # SECURITY LOCK: Only Pro+ users can map actions to Identities
        # ---------------------------------------------------------
        if current_user.access_level >= 2:
            identity_id = request.form.get('identity_id', type=int)
        else:
            identity_id = None

        new_session = FocusSession(
            user_id=current_user.id,
            name=name.strip(),
            target_date=target_date,
            target_duration_minutes=duration or 60,
            status=SessionStatus.NOT_STARTED,
            queue_order=max_order + 1,
            total_paused_seconds=0,
            identity_id=identity_id
        )
        db.session.add(new_session)

    elif convert_type == 'experience':
        bucket_id = request.form.get('bucket_id', type=int)
        details = request.form.get('details')

        bucket = db.session.get(TimeBucket, bucket_id) if bucket_id else None
        if not bucket or bucket.user_id != current_user.id:
            return redirect(url_for('braindumps_view.index'))

        # Experience does not use user_id
        new_exp = Experience(
            name=name.strip(),
            details=details.strip() if details else None
        )
        db.session.add(new_exp)
        db.session.flush()

        link = BucketExperience(
            bucket_id=bucket.id,
            experience_id=new_exp.id
        )
        db.session.add(link)

    elif convert_type == 'journal':
        journal_id = request.form.get('journal_id', type=int)
        content = request.form.get('journal_content')
        
        journal = db.session.get(Journal, journal_id) if journal_id else None
        # Without a journal there is nowhere to put it, so the thought stays in the inbox
        if not journal or journal.user_id != current_user.id or not content:
            flash('Pick a journal first.', 'error')
            return redirect(url_for('braindumps_view.index'))

        db.session.add(JournalEntry(journal_id=journal.id, content=content.strip()))

    # Clear it from the Inbox
    db.session.delete(dump)
    db.session.commit()
    flash('Successfully converted thought.', 'success')
    return redirect(url_for('braindumps_view.index'))
