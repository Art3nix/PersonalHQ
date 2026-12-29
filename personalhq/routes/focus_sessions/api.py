"""Module defining the API routes for Focus Sessions."""

from datetime import datetime, timedelta
from flask import Blueprint, request, redirect, url_for, jsonify
from flask_login import login_required, current_user
from personalhq.extensions import db, limiter
from personalhq.models.focussessions import FocusSession, SessionStatus
from personalhq.models.identities import Identity
from personalhq.services import focus_service
from personalhq.services.time_service import get_logical_today

focus_api_bp = Blueprint('focus_api', __name__, url_prefix='/actions/focus')

def _own_session(session_id):
    session = db.session.get(FocusSession, session_id)
    return session if session and session.user_id == current_user.id else None

def _own_identity_id():
    identity_id = request.form.get('identity_id', type=int)
    identity = db.session.get(Identity, identity_id) if identity_id else None
    return identity.id if identity and identity.user_id == current_user.id else None

def _date(text, default):
    try:
        return datetime.strptime(text or '', '%Y-%m-%d').date()
    except ValueError:
        return default

@focus_api_bp.route('/start', methods=['POST'])
@login_required
def start():
    """Starts a timer. Nothing has to be filled in first."""
    data = request.get_json(silent=True) or {}
    session = focus_service.start_now(current_user, data.get('name'), data.get('minutes'))
    return jsonify({"status": "success", "session_id": session.id}), 201

@focus_api_bp.route('/log', methods=['POST'])
@login_required
def log_past():
    """Records work that was done without the timer."""
    data = request.get_json(silent=True) or {}
    session = focus_service.log_past(current_user, data.get('minutes'), data.get('name'))
    return jsonify({"status": "success", "session_id": session.id, "minutes": session.target_duration_minutes}), 201

@focus_api_bp.route('/<int:session_id>/pause', methods=['POST'])
@login_required
def pause(session_id):
    """Pauses the active timer."""
    session = db.session.get(FocusSession, session_id)
    if not session or session.user_id != current_user.id:
        return jsonify({"status": "error", "message": "Not found."}), 404
    if focus_service.pause_session(session_id):
        return jsonify({"status": "success", "message": "Timer paused."}), 200
    return jsonify({"status": "error", "message": "Could not pause session."}), 400

@focus_api_bp.route('/<int:session_id>/resume', methods=['POST'])
@login_required
def resume(session_id):
    """Resumes a paused timer."""
    session = db.session.get(FocusSession, session_id)
    if not session or session.user_id != current_user.id:
        return jsonify({"status": "error", "message": "Not found."}), 404
    if focus_service.resume_session(session_id):
        return jsonify({"status": "success", "message": "Timer resumed."}), 200
    return jsonify({"status": "error", "message": "Could not resume session."}), 400

@focus_api_bp.route('/<int:session_id>/finish', methods=['POST'])
@login_required
def finish(session_id):
    """Stops the timer. The time is recorded as it is; the name and minutes can be changed afterwards."""
    session = _own_session(session_id)
    if not session:
        return jsonify({"status": "error", "message": "Not found."}), 404
    result = focus_service.finish_session(session)
    if not result:
        return jsonify({"status": "error", "message": "This session is not running."}), 400
    return jsonify({"status": "success", **result})

@focus_api_bp.route('/<int:session_id>/reopen', methods=['POST'])
@login_required
def reopen(session_id):
    """Undoes a stop."""
    session = _own_session(session_id)
    if not session:
        return jsonify({"status": "error", "message": "Not found."}), 404
    if not focus_service.reopen_session(session, (request.get_json(silent=True) or {}).get('planned')):
        return jsonify({"status": "error", "message": "This session cannot be reopened."}), 400
    return jsonify({"status": "success"})

@focus_api_bp.route('/<int:session_id>/details', methods=['POST'])
@login_required
def details(session_id):
    """Changes the name or the minutes, whichever is sent."""
    session = _own_session(session_id)
    if not session:
        return jsonify({"status": "error", "message": "Not found."}), 404
    data = request.get_json(silent=True) or {}
    focus_service.update_details(session, data.get('name'), data.get('minutes'))
    return jsonify({"status": "success", "name": session.name, "minutes": session.target_duration_minutes})

@focus_api_bp.route('/<int:session_id>/clear', methods=['POST'])
@login_required
def clear(session_id):
    """Forgets the time that was tracked."""
    session = _own_session(session_id)
    if not session:
        return jsonify({"status": "error", "message": "Not found."}), 404
    focus_service.clear_session(session, (request.get_json(silent=True) or {}).get('planned'))
    return jsonify({"status": "success"})

@focus_api_bp.route('/<int:session_id>/status', methods=['GET'])
@login_required
@limiter.exempt
def status(session_id):
    """Fetches the true server-side time and state for the UI clock."""
    session = db.session.get(FocusSession, session_id)
    if not session or session.user_id != current_user.id:
        return jsonify({"status": "error", "message": "Not found."}), 404
    data = focus_service.get_session_time_data(session_id)
    if data:
        return jsonify({"status": "success", "data": data}), 200
    return jsonify({"status": "error", "message": "Session not found."}), 404

@focus_api_bp.route('/schedule', methods=['POST'])
@login_required
def schedule_session():
    """Adds a session from the planner. `when` is a one-tap choice; the full form sends a date."""
    name = request.form.get('name')
    when = request.form.get('when')
    minutes = request.form.get('target_duration_minutes')
    if when == 'now':
        focus_service.start_now(current_user, name, minutes)
        return redirect(url_for('dashboard.index'))

    today = get_logical_today(current_user)
    day = today + timedelta(days=1) if when == 'tomorrow' else _date(request.form.get('target_date'), today)
    focus_service.add_session(current_user, name, minutes, day, _own_identity_id())
    db.session.commit()
    return redirect(url_for('focus_view.planner'))

@focus_api_bp.route('/<int:session_id>/toggle', methods=['POST'])
@login_required
def toggle_session(session_id):
    """Toggles a scheduled focus session between NOT_STARTED and FINISHED."""
    session_record = db.session.get(FocusSession, session_id)
    if not session_record or session_record.user_id != current_user.id:
        return jsonify({"status": "error"}), 404

    if session_record.status == SessionStatus.FINISHED:
        session_record.status = SessionStatus.NOT_STARTED
        session_record.start_time = None
        session_record.end_time = None
        session_record.total_paused_seconds = 0
        session_record.last_paused_tick = None
    else:
        session_record.status = SessionStatus.FINISHED

    db.session.commit()

    return jsonify({
        "status": "success",
        "is_finished": session_record.status == SessionStatus.FINISHED
    })

@focus_api_bp.route('/reorder', methods=['POST'])
@login_required
def reorder_sessions():
    """Updates the queue_order and target_date of focus sessions."""
    data = request.get_json()
    session_ids = data.get('session_ids', [])
    new_date_str = data.get('target_date')

    if not session_ids:
        return jsonify({"status": "error", "message": "No session IDs provided"}), 400

    new_date = None
    if new_date_str:
        new_date = datetime.strptime(new_date_str, '%Y-%m-%d').date()

    for index, session_id in enumerate(session_ids):
        session_record = db.session.get(FocusSession, session_id)
        if session_record and session_record.user_id == current_user.id:
            session_record.queue_order = index + 1
            if new_date:
                session_record.target_date = new_date

    db.session.commit()
    return jsonify({"status": "success"})

@focus_api_bp.route('/<int:session_id>/edit', methods=['POST'])
@login_required
def edit_session(session_id):
    """Updates an existing focus session's details."""
    session = db.session.get(FocusSession, session_id)

    if not session or session.user_id != current_user.id:
        return redirect(url_for('focus_view.planner'))

    name = request.form.get('name')
    target_date_str = request.form.get('target_date')
    duration = request.form.get('target_duration_minutes', type=int)

    if name and target_date_str:
        session.name = name.strip()
        session.target_date = datetime.strptime(target_date_str, '%Y-%m-%d').date()
        if duration:
            session.target_duration_minutes = duration

        # --- SECURITY LOCK ---
        if current_user.access_level >= 2:
            session.identity_id = request.form.get('identity_id', type=int) or None
        # ---------------------
        db.session.commit()

    return redirect(url_for('focus_view.planner'))

@focus_api_bp.route('/<int:session_id>/delete', methods=['POST'])
@login_required
def delete_session(session_id):
    """Deletes a scheduled focus session."""
    session = db.session.get(FocusSession, session_id)

    if session and session.user_id == current_user.id:
        name = session.name
        db.session.delete(session)
        db.session.commit()
        from flask import flash
        flash(f'"{name}" removed from queue.', 'success')

    return redirect(url_for('focus_view.planner'))

@focus_api_bp.route('/carry-over', methods=['POST'])
@login_required
def carry_over():
    """Moves unfinished sessions from the last two weeks to today."""
    count = focus_service.carry_over_sessions(current_user.id)
    return jsonify({
        "status": "success",
        "carried_over": count,
        "message": f"Moved {count} session{'s' if count != 1 else ''} to today."
    })
