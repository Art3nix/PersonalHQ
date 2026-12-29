"""Endpoints that take one line, or one tap, and need nothing else."""

from flask import Blueprint, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required

from personalhq.extensions import db
from personalhq.models.braindumps import BrainDump
from personalhq.services import invite_service
from personalhq.services.capture_service import CaptureError, capture

capture_bp = Blueprint('capture', __name__, url_prefix='/actions/capture')


@capture_bp.route('', methods=['POST'])
@login_required
def add():
    """Saves a line of text as anything: a thought, a timer, a journal entry, a habit or an experience."""
    data = request.get_json(silent=True) or {}
    try:
        message = capture(current_user, data.get('content'), data.get('to', 'inbox'))
    except CaptureError as error:
        return jsonify({"status": "error", "message": str(error)}), 400
    return jsonify({"status": "success", "message": message}), 201


@capture_bp.route('/form', methods=['POST'])
@login_required
def add_from_form():
    """The same for a plain form, which then goes back to the page of that feature."""
    to = request.form.get('to', 'inbox')
    try:
        flash(capture(current_user, request.form.get('content'), to) + '.', 'success')
    except CaptureError as error:
        flash(str(error), 'error')
    page = {
        'focus': 'dashboard.index', 'journal': 'journals_view.index',
        'habit': 'habits_view.manage', 'life': 'time_buckets_view.manage'
    }.get(to, 'braindumps_view.index')
    return redirect(url_for(page))


@capture_bp.route('/thoughts/<int:dump_id>', methods=['POST'])
@login_required
def move_thought(dump_id):
    """Turns a thought from the inbox into something else. It leaves the inbox only if that worked."""
    thought = db.session.get(BrainDump, dump_id)
    to = request.form.get('to', '')
    if not thought or thought.user_id != current_user.id or to == 'inbox':
        return redirect(url_for('braindumps_view.index'))
    try:
        message = capture(current_user, thought.content, to)
    except CaptureError as error:
        flash(str(error), 'error')
        return redirect(url_for('braindumps_view.index'))
    db.session.delete(thought)
    db.session.commit()
    if to == 'focus':
        return redirect(url_for('dashboard.index'))
    flash(f'{message}.', 'success')
    return redirect(url_for('braindumps_view.index'))


@capture_bp.route('/invite', methods=['POST'])
@login_required
def answer_invite():
    """Answers today's question, or puts it away."""
    data = request.get_json(silent=True) or {}
    if data.get('kind') == 'skip':
        invite_service.close(current_user)
        return jsonify({"status": "success", "message": "", "started": False})
    item_id = data.get('id')
    try:
        result = invite_service.answer(
            current_user, data.get('kind'), item_id if isinstance(item_id, int) else None, data.get('value')
        )
    except CaptureError as error:
        return jsonify({"status": "error", "message": str(error)}), 400
    return jsonify({"status": "success", **result})
