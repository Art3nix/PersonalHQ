"""Module defining the API and view routes for Habits."""

from datetime import datetime
from flask import Blueprint, request, redirect, url_for, jsonify, flash
from flask_login import login_required, current_user
from personalhq.models.habits import Habit, HabitFrequency
from personalhq.extensions import db
from personalhq.services.time_service import get_logical_today
from personalhq.services.habit_service import describe_habit, get_or_create_log

habits_api_bp = Blueprint('habits_api', __name__, url_prefix='/actions/habits')

def _get_date_from_request(data: dict):
    """Safely parse a date from request data, defaulting to today."""
    target_date_str = data.get('date')
    if target_date_str:
        try:
            return datetime.strptime(target_date_str, '%Y-%m-%d').date()
        except ValueError:
            pass
    return get_logical_today(current_user)

def _change_log(habit_id, change):
    """Applies a change to one day of a habit and returns its new state."""
    habit = db.session.get(Habit, habit_id)
    if not habit or habit.user_id != current_user.id:
        return jsonify({"status": "error"}), 404

    log = get_or_create_log(habit, _get_date_from_request(request.get_json(silent=True) or {}))
    change(log)
    db.session.commit()
    return jsonify(describe_habit(habit, log))

@habits_api_bp.route('/<int:habit_id>/toggle', methods=['POST'])
@login_required
def toggle_habit(habit_id):
    """Marks a day as done, or clears it if it already counts as done."""
    def change(log):
        done = log.is_tiny or log.progress >= log.target_at_time
        log.progress = 0 if done else log.target_at_time
        log.is_tiny = False
    return _change_log(habit_id, change)

@habits_api_bp.route('/<int:habit_id>/tiny', methods=['POST'])
@login_required
def log_tiny_version(habit_id):
    """Records the small version. It counts as showing up."""
    def change(log):
        log.is_tiny = True
    return _change_log(habit_id, change)

@habits_api_bp.route('/create', methods=['POST'])
@login_required
def create_habit():
    name = request.form.get('name')
    icon = request.form.get('icon')
    frequency_str = request.form.get('frequency')
    description = request.form.get('description')
    trigger = request.form.get('trigger')
    target_count = request.form.get('target_count', 1, type=int)
    tiny_version = request.form.get('tiny_version', '').strip()

    if not name or not frequency_str or not icon:
        return redirect(url_for('habits_view.manage'))

    frequency = HabitFrequency.DAILY if frequency_str == 'DAILY' else HabitFrequency.WEEKLY
    
    # ---------------------------------------------------------
    # SECURITY LOCK 1: Habit Limit (Max 3 for Basic)
    # ---------------------------------------------------------
    if current_user.access_level < 2:
        active_count = Habit.query.filter_by(user_id=current_user.id, is_active=True).count()
        if active_count >= 3:
            flash("You've reached your foundation limit of 3 habits. Upgrade your space to add more.", "info")
            return redirect(url_for('habits_view.manage'))

    # ---------------------------------------------------------
    # SECURITY LOCK 2: Identity Mapping (Pro Only)
    # ---------------------------------------------------------
    if current_user.access_level >= 2:
        identity_id = request.form.get('identity_id', type=int)
    else:
        identity_id = None
    # ---------------------------------------------------------

    craving = request.form.get('craving', '').strip()
    reward = request.form.get('reward', '').strip()

    new_habit = Habit(
        user_id=current_user.id,
        name=name.strip(),
        icon=icon.strip(),
        frequency=frequency,
        identity_id=identity_id,
        tiny_version=tiny_version or None,
        target_count=target_count,
        description=description.strip() if description else None,
        trigger=trigger.strip() if trigger else None,
        craving=craving if craving else None,
        reward=reward if reward else None,
    )

    db.session.add(new_habit)
    db.session.commit()
    flash(f'Habit "{new_habit.name}" created successfully.', 'success')
    return redirect(url_for('habits_view.manage'))

@habits_api_bp.route('/<int:habit_id>/edit', methods=['POST'])
@login_required
def edit_habit(habit_id):
    habit = db.session.get(Habit, habit_id)
    if not habit or habit.user_id != current_user.id:
        return redirect(url_for('habits_view.manage'))

    name = request.form.get('name')
    icon = request.form.get('icon')
    frequency_str = request.form.get('frequency')
    identity_id = request.form.get('identity_id', type=int)
    description = request.form.get('description', '').strip()
    trigger = request.form.get('trigger', '').strip()
    target_count = request.form.get('target_count', 1, type=int)

    if name and frequency_str and icon:
        habit.name = name.strip()
        habit.icon = icon.strip()
        habit.frequency = HabitFrequency.DAILY if frequency_str == 'DAILY' else HabitFrequency.WEEKLY
        
        # --- SECURITY LOCK ---
        if current_user.access_level >= 2:
            habit.identity_id = identity_id or None
        else:
            habit.identity_id = None
        # ---------------------

        habit.description = description if description else None
        habit.trigger = trigger if trigger else None
        habit.target_count = target_count
        habit.tiny_version = request.form.get('tiny_version', '').strip() or None
        craving = request.form.get('craving', '').strip()
        reward = request.form.get('reward', '').strip()
        habit.craving = craving if craving else None
        habit.reward = reward if reward else None
        db.session.commit()
        flash(f'"{habit.name}" updated.', 'success')

    return redirect(url_for('habits_view.manage'))

@habits_api_bp.route('/<int:habit_id>/delete', methods=['POST'])
@login_required
def delete_habit(habit_id):
    habit = db.session.get(Habit, habit_id)
    if habit and habit.user_id == current_user.id:
        name = habit.name
        db.session.delete(habit)
        db.session.commit()
        flash(f'"{name}" deleted.', 'success')
    return redirect(url_for('habits_view.manage'))

@habits_api_bp.route('/<int:habit_id>/log', methods=['POST'])
@login_required
def log_habit_progress(habit_id):
    def change(log):
        log.progress += 1
    return _change_log(habit_id, change)

@habits_api_bp.route('/<int:habit_id>/unlog', methods=['POST'])
@login_required
def unlog_habit_progress(habit_id):
    def change(log):
        log.progress = max(0, log.progress - 1)
        log.is_tiny = False
    return _change_log(habit_id, change)

@habits_api_bp.route('/<int:habit_id>/archive', methods=['POST'])
@login_required
def archive_habit(habit_id):
    habit = db.session.get(Habit, habit_id)
    if habit and habit.user_id == current_user.id:
        habit.is_active = False
        db.session.commit()
    return redirect(url_for('habits_view.manage'))

@habits_api_bp.route('/<int:habit_id>/unarchive', methods=['POST'])
@login_required
def unarchive_habit(habit_id):
    habit = db.session.get(Habit, habit_id)
    if habit and habit.user_id == current_user.id:

        # --- SECURITY LOCK: Habit Limit ---
        if current_user.access_level < 2:
            active_count = Habit.query.filter_by(user_id=current_user.id, is_active=True).count()
            if active_count >= 3:
                flash("You've reached your foundation limit of 3 habits. Upgrade to unarchive more.", "info")
                return redirect(url_for('habits_view.manage'))
        # ----------------------------------

        habit.is_active = True
        db.session.commit()
    return redirect(url_for('habits_view.manage'))
