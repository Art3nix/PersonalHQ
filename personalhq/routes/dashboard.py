"""Module defining the main dashboard view."""

from datetime import timedelta
from flask import Blueprint, render_template, redirect, request, url_for, current_app, flash
from flask_login import login_required, current_user
from personalhq.models.habits import Habit
from personalhq.models.focussessions import SessionStatus
from personalhq.models.timebuckets import TimeBucket
from personalhq.models.experiences import Experience
from personalhq.models.bucket_experience import BucketExperience
from personalhq.services.time_service import get_local_now, get_logical_today
from personalhq.services.habit_service import current_count, get_habit_status, load_logs, load_rhythms
from personalhq.services import focus_service
from personalhq.services.invite_service import pick_invite
from personalhq.services.today_service import (
    find_paused, get_day_size, load_usual_minutes, open_sessions, set_day_size, suggest, unfinished_sessions_query
)
from personalhq.models.dailynotes import DailyNote
from personalhq.extensions import db

dashboard_bp = Blueprint('dashboard', __name__, url_prefix='/dashboard')

@dashboard_bp.route('/')
@login_required
def index():
    """Renders the main command center dashboard."""

    habits = Habit.query.filter_by(user_id=current_user.id, is_active=True).order_by(Habit.id).all()
    today = get_logical_today(current_user)
    yesterday = today - timedelta(days=1)
    now = get_local_now()

    # ── HABITS ──
    habit_ids = [h.id for h in habits]
    logs = load_logs(habit_ids, today - timedelta(days=27))
    rhythms = load_rhythms(habit_ids, today)
    habit_statuses = {h.id: get_habit_status(h, logs[h.id], today) for h in habits}
    current_counts = {h.id: current_count(h, logs[h.id], today) for h in habits}
    done_today = sum(1 for h in habits if today in logs[h.id])
    days_shown_up = len({day for days in logs.values() for day in days if day <= today})

    # Forgetting to log is not the same as not doing it, so these also get "Did it yesterday"
    paused = find_paused(habits, logs, today)

    day_size = get_day_size(current_user, today)

    focus_service.settle_forgotten(current_user.id, today)
    queued_sessions = open_sessions(current_user.id, today)

    # ── WHAT TO DO NEXT ──
    suggestions = suggest(
        [h for h in habits if habit_statuses[h.id] == 'OPEN'],
        queued_sessions, rhythms, load_usual_minutes(current_user, habit_ids, today), paused,
        day_size, now.hour * 60 + now.minute
    )

    # A session that is under way is the one thing. Until then the timer waits behind the suggestion.
    session_running = any(s.status != SessionStatus.NOT_STARTED for s in queued_sessions)

    # A lighter day only shows the sessions that are already running
    set_aside = 0
    if day_size != "full":
        running = [s for s in queued_sessions if s.status != SessionStatus.NOT_STARTED]
        set_aside = len(queued_sessions) - len(running)
        queued_sessions = running

    # ── DEEP WORK WITHOUT PLANNING ──
    open_names = {s.name for s in queued_sessions}
    recent_work = [name for name in focus_service.recent_names(current_user.id) if name not in open_names]

    # ── ONE QUESTION FROM A QUIET FEATURE ──
    # It waits while something more important is on screen
    invite = None
    if day_size != "rest" and not session_running and not current_user.away_since:
        invite = pick_invite(current_user, today)

    # ── COMING BACK ──
    welcome_back = None
    if current_user.away_since:
        welcome_back = {
            'days_away': (today - current_user.away_since).days,
            'days_total': sum(rhythms[habit_id].total for habit_id in habit_ids),
            'unfinished': unfinished_sessions_query(current_user.id, today).count()
        }

    # ── TIME BUCKETS & URGENCY MATH ──
    time_buckets = TimeBucket.query.filter_by(user_id=current_user.id).order_by(TimeBucket.start_date.asc()).all()

    active_bucket = None
    for bucket in time_buckets:
        if bucket.start_date <= today <= bucket.end_date:
            active_bucket = bucket
            break

    bucket_progress = 0
    time_left_str = ""
    is_urgent = False
    upcoming_experiences = []

    if active_bucket:
        # 1. Calculate the ruthless passage of time (Progress Bar %)
        total_days = (active_bucket.end_date - active_bucket.start_date).days
        days_passed = (today - active_bucket.start_date).days
        if total_days > 0:
            bucket_progress = min(max((days_passed / total_days) * 100, 0), 100)

        # 2. Calculate Time Left and trip the Urgency alarms
        days_left = (active_bucket.end_date - today).days
        if days_left <= 30:
            time_left_str = f"{days_left} days left"
            is_urgent = True
        elif days_left <= 365:
            months_left = days_left // 30
            time_left_str = f"{months_left} months left"
            is_urgent = True
        else:
            years_left = days_left // 365
            time_left_str = f"{years_left} years left"
            # Turn urgent if the bucket is more than 80% over, even if years are left
            is_urgent = (bucket_progress > 80)

        # 3. Fetch exactly what needs to be done before time runs out
        upcoming_experiences = Experience.query.join(BucketExperience).filter(
            BucketExperience.bucket_id == active_bucket.id,
            Experience.is_completed == False
        ).all()

    # ── GREETING ──
    hour = now.hour
    if hour < 12: greeting = "Good morning"
    elif hour < 17: greeting = "Good afternoon"
    elif hour < 21: greeting = "Good evening"
    else: greeting = "Working late"

    # ==========================================
    # AI COACH CONTEXT (PRO TIER ONLY)
    # ==========================================
    ai_daily_briefing = None
    ai_focus_empty_state = None
    ai_habit_empty_state = None
    ai_chapter_empty_state = None

    if current_user.access_level >= 2:
        # 1. Fetch the DailyNote for the current logical day
        daily_note = DailyNote.query.filter_by(
            user_id=current_user.id,
            logical_date=get_logical_today(current_user)
        ).first()

        # 2. Safely extract the page-level contexts
        ai_daily_briefing = daily_note.ai_daily_briefing if daily_note else None
        ai_focus_empty_state = daily_note.ai_focus_empty_state if daily_note else None
        ai_habit_empty_state = daily_note.ai_habit_empty_state if daily_note else None
        ai_chapter_empty_state = daily_note.ai_chapter_empty_state if daily_note else None

        if current_app.config['TEST_AI_NUDGES'] is True:
            ai_daily_briefing = "You have one session planned today. If only one thing happens, let it be that."

            # TASK-SPECIFIC AI MOCK DATA
            for session in queued_sessions:
                # You would replace this with actual AI logic later
                if "Sidehustle" in session.name or "Code" in session.name:
                    session.ai_intention = "System design requires unbroken logic chains. Close your email."
                else:
                    session.ai_intention = "Deep work requires deep focus. Put your phone in another room."
            
            # Empty States (Replacing the static paragraphs)
            ai_focus_empty_state = "Nothing planned, and that is fine. Plan something if you want protected time."
            ai_habit_empty_state = "Based on your focus on deep work, adding a 'Morning Walk' habit might help you clear your mind before sessions."
            ai_chapter_empty_state = "You are currently in a heavy execution phase of life. Let's give this chapter a name to solidify that identity."

            for habit in habits:
                if habit_statuses[habit.id] == 'COMPLETED':
                    habit.ai_insight = f"That makes {rhythms[habit.id].total} so far. All of them count."
                elif habit.tiny_version:
                    habit.ai_insight = f"If today is tight, this is enough: {habit.tiny_version}."
                else:
                    habit.ai_insight = None
    else:
        # Clear object-level insights for Basic tier
        for habit in habits:
            habit.ai_insight = None
            habit.ai_celebration = None
        for session in queued_sessions:
            session.ai_intention = None
    # ==========================================

    return render_template(
        'dashboard/dashboard.html',
        habits=habits,
        habit_statuses=habit_statuses,
        current_counts=current_counts,
        queued_sessions=queued_sessions,
        SessionStatus=SessionStatus,
        today=today,
        greeting=greeting,
        rhythms=rhythms,
        habit_days=logs,
        set_aside=set_aside,
        session_running=session_running,
        usual_minutes=focus_service.usual_minutes(current_user.id),
        recent_work=recent_work,
        default_session_name=focus_service.DEFAULT_NAME,
        invite=invite,
        done_today=done_today,
        days_shown_up=days_shown_up,
        yesterday=yesterday,
        can_add_yesterday=paused,
        day_size=day_size,
        suggestions=suggestions,
        welcome_back=welcome_back,
        active_bucket=active_bucket,
        bucket_progress=bucket_progress,
        time_left_str=time_left_str,
        is_urgent=is_urgent,
        upcoming_experiences=upcoming_experiences,
        ai_daily_briefing=ai_daily_briefing,
        ai_focus_empty_state=ai_focus_empty_state,
        ai_habit_empty_state=ai_habit_empty_state,
        ai_chapter_empty_state=ai_chapter_empty_state
    )

@dashboard_bp.route('/onboarding')
@login_required
def onboarding():
    # If they somehow navigate here but already have data, send them to the dashboard
    if current_user.identities or current_user.journals or current_user.habits:
        return redirect(url_for('dashboard.index'))

    return render_template('onboarding/index.html')

@dashboard_bp.route('/day-size', methods=['POST'])
@login_required
def change_day_size():
    """Sets how much today should ask for. Also closes the welcome back when it comes from there."""
    set_day_size(current_user, request.form.get('size', ''), get_logical_today(current_user))
    current_user.away_since = None
    db.session.commit()
    return redirect(url_for('dashboard.index'))

@dashboard_bp.route('/toggle-end-day', methods=['POST'])
@login_required
def toggle_end_day():
    """Manually fast-forwards the user's dashboard to tomorrow, or undoes it."""
    
    # 1. Temporarily clear the override to find out what the 'true' day currently is
    current_override = current_user.day_closed_on
    current_user.day_closed_on = None
    true_base_today = get_logical_today(current_user)
    
    # 2. Toggle the state
    if current_override == true_base_today:
        # It was closed. Reopen it.
        current_user.day_closed_on = None
        flash("Day reopened. You are back in today.", "success")
    else:
        # It was open. Close it.
        current_user.day_closed_on = true_base_today
        flash("Day closed early. Welcome to tomorrow.", "success")
        
    db.session.commit()
    return redirect(url_for('dashboard.index'))

from flask import jsonify
from flask_login import login_required, current_user
from personalhq.services.ai_service import generate_daily_context
from personalhq.services.time_service import get_logical_today
from personalhq.models.dailynotes import DailyNote

@dashboard_bp.route('/test-ai-daily') # Make sure to attach this to a valid Blueprint if needed
@login_required
def test_ai_daily():
    """Temporary testing route to trigger the AI Coach."""
    
    logical_today = get_logical_today(current_user)
    
    # 1. Manually delete today's note if it exists so we force a fresh AI generation
    existing_note = DailyNote.query.filter_by(user_id=current_user.id, logical_date=logical_today).first()
    if existing_note:
        db.session.delete(existing_note)
        db.session.commit()
        print("🗑️ Deleted existing Daily Note for testing.")

    print("🤖 Triggering AI Daily Context Generation...")
    
    # 2. Run the master function
    new_note = generate_daily_context(current_user, logical_today)
    
    if not new_note:
        return jsonify({"status": "error", "message": "AI Generation failed. Check console."}), 500
        
    # 3. Return the generated data to the browser so you can read it instantly
    return jsonify({
        "status": "success",
        "date": str(new_note.logical_date),
        "global_briefing": new_note.ai_daily_briefing,
        "empty_states": {
            "focus": new_note.ai_focus_empty_state,
            "habit": new_note.ai_habit_empty_state,
            "inbox": new_note.ai_inbox_subtitle
        }
    })