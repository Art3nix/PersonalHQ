"""Module defining the HTML View routes for Habit Management."""

import json
import calendar as py_calendar
from collections import Counter, defaultdict
from datetime import date, timedelta
from flask import Blueprint, request, render_template, current_app
from flask_login import login_required, current_user
from personalhq.models.habits import Habit, HabitFrequency
from personalhq.models.habit_logs import HabitLog
from personalhq.models.identities import Identity
from personalhq.models.dailynotes import DailyNote
from personalhq.services.time_service import get_logical_today
from personalhq.services.habit_service import (
    RHYTHM_DAYS, current_count, get_habit_status, load_logs, load_rhythms, log_count, shown_up_filter
)

habits_view_bp = Blueprint('habits_view', __name__, url_prefix='/habits')

@habits_view_bp.route('/')
@login_required
def manage():
    """Renders the detailed habit analytics and management page."""
    today = get_logical_today(current_user)
    start_of_week = today - timedelta(days=today.weekday())
    end_of_week = start_of_week + timedelta(days=6)

    all_habits = Habit.query.filter_by(user_id=current_user.id, is_active=True).order_by(Habit.id).all()
    archived_habits = Habit.query.filter_by(user_id=current_user.id, is_active=False).order_by(Habit.id).all()

    habit_ids = [h.id for h in all_habits]
    logs = load_logs(habit_ids, today - timedelta(days=29))
    rhythms = load_rhythms(habit_ids + [h.id for h in archived_habits], today)
    habit_statuses = {h.id: get_habit_status(h, logs[h.id], today) for h in all_habits}
    current_counts = {h.id: current_count(h, logs[h.id], today) for h in all_habits}

    # How many habits had a day, for every date with at least one
    counts_by_day = Counter(day for habit_logs in logs.values() for day in habit_logs if day <= today)

    heatmap_data = []
    for i in range(29, -1, -1):
        day = today - timedelta(days=i)
        count = counts_by_day[day]
        heatmap_data.append({'date': day.strftime('%b %d'), 'count': count, 'intensity': min(count, 4)})

    dow_counts = [0] * 7
    for day, count in counts_by_day.items():
        dow_counts[day.weekday()] += count

    # The last 7 days per habit. The date goes back to the toggle API when a square is clicked.
    habit_history = {
        h.id: [((today - timedelta(days=i)) in logs[h.id], (today - timedelta(days=i)).isoformat())
               for i in range(6, -1, -1)]
        for h in all_habits
    }

    daily_count = sum(1 for h in all_habits if h.frequency == HabitFrequency.DAILY)

    identities = Identity.query.filter_by(user_id=current_user.id).all()

    # ==========================================
    # AI COACH CONTEXT (PRO TIER ONLY)
    # ==========================================
    daily_note = DailyNote.query.filter_by(user_id=current_user.id, logical_date=today).first()

    # Default to None for Basic users
    ai_habits_subtitle = None
    ai_habits_empty_state = None
    ai_heatmap_analysis = None
    ai_dow_analysis = None

    if current_user.access_level >= 2:
        # Fetch from DB (Mapping exactly to the DailyNote model)
        ai_habits_subtitle = daily_note.ai_habits_subtitle if daily_note else None
        ai_habits_empty_state = daily_note.ai_habits_empty_state if daily_note else None
        ai_heatmap_analysis = daily_note.ai_heatmap_analysis if daily_note else None
        ai_dow_analysis = daily_note.ai_dow_analysis if daily_note else None

        if current_app.config.get('TEST_AI_NUDGES') is True:
            if not all_habits:
                ai_habits_empty_state = "A system of atomic habits is the foundation of a high-performance life. Pick one small thing you want to do every day and build from there."
            else:
                ai_habits_subtitle = "Your daily systems are running smoothly. Keep casting votes for your identity."

            # 1. Sidebar Analytics Coaching
            ai_heatmap_analysis = "Your intensity is highest mid-week. Weekends look different, so a smaller version might suit them."
            ai_dow_analysis = "Mondays and Sundays are when you show up most. That could be a good place to put something new."

            # 2. Individual Habit Coaching
            for habit in all_habits:
                if habit_statuses[habit.id] == 'COMPLETED':
                    habit.ai_insight = f"That makes {rhythms[habit.id].total} so far. All of them count."
                elif not habit.tiny_version:
                    habit.ai_insight = "What is the smallest version of this that would still count? Add it for the days that go sideways."
                else:
                    habit.ai_insight = None
    else:
        # Ensure Basic users don't see stray insights loaded onto the habit objects
        for habit in all_habits:
            habit.ai_insight = None
    # ==========================================


    return render_template(
        'habits/manage.html',
        habits=all_habits,
        archived_habits=archived_habits,
        current_counts=current_counts,
        habit_statuses=habit_statuses,
        rhythms=rhythms,
        stats={
            "days_shown_up": sum(1 for i in range(RHYTHM_DAYS) if counts_by_day[today - timedelta(days=i)]),
            "daily": daily_count,
            "weekly": len(all_habits) - daily_count
        },
        heatmap_data=heatmap_data,
        dow_counts=json.dumps(dow_counts),
        habit_history=habit_history,
        HabitFrequency=HabitFrequency,
        identities=identities,
        today=today,
        start_of_week=start_of_week,
        end_of_week=end_of_week,
        ai_habits_subtitle=ai_habits_subtitle,
        ai_habits_empty_state=ai_habits_empty_state,
        ai_heatmap_analysis=ai_heatmap_analysis,
        ai_dow_analysis=ai_dow_analysis
    )

@habits_view_bp.route('/calendar')
@login_required
def habit_calendar():
    today = get_logical_today(current_user)
    year = request.args.get('year', today.year, type=int)
    month = request.args.get('month', today.month, type=int)
    
    # 1. Grab a LIST of filters from the URL (e.g., ?habit_id=1&habit_id=3)
    habit_ids = request.args.getlist('habit_id', type=int)

    cal = py_calendar.monthcalendar(year, month)
    start_date = date(year, month, 1)
    next_month = month % 12 + 1
    next_year = year + 1 if month == 12 else year
    end_date = date(next_year, next_month, 1) - timedelta(days=1)

    # 2. Fetch ALL user habits for the dropdown menu
    user_all_habits = Habit.query.filter_by(user_id=current_user.id).all()
    
    # 3. Isolate the specifically selected habits
    selected_habits = [h for h in user_all_habits if h.id in habit_ids]
    
    # If no filters are active, calculate math against ALL habits
    active_habits = selected_habits if selected_habits else user_all_habits

    # 4. Filter the SQL Query
    logs_query = HabitLog.query.join(Habit).filter(
        Habit.user_id == current_user.id,
        HabitLog.completed_date >= start_date,
        HabitLog.completed_date <= end_date,
        shown_up_filter()
    )
    if selected_habits:
        logs_query = logs_query.filter(HabitLog.habit_id.in_([h.id for h in selected_habits]))
    logs = logs_query.all()

    # Pass only the active habits to the JS UI
    habits_list = [{
        'id': h.id, 
        'name': h.name, 
        'icon': h.icon,
        'target': h.target_count, 
        'freq': h.frequency.name,
        'theme': h.identity.color if h.identity and h.identity.color else 'indigo'
    } for h in active_habits]

    date_habit_logs = defaultdict(list)
    for log in logs:
        date_habit_logs[log.completed_date.strftime('%Y-%m-%d')].append(log)

    day_dots = defaultdict(set)
    for d_str, day_logs in date_habit_logs.items():
        for log in day_logs:
            identity = log.habit.identity
            day_dots[d_str].add(identity.color if identity and identity.color else 'indigo')

    days_shown_up = len(date_habit_logs)

    # Calculate Top Identity
    identity_counts = defaultdict(int)
    for log in logs:
        if log.habit.identity:
            identity_counts[log.habit.identity] += 1

    top_identity_name = "Mixed Focus"
    top_identity_color = "stone"
    top_identity_score = 0
    
    if identity_counts:
        top_identity = max(identity_counts, key=identity_counts.get)
        top_identity_name = top_identity.name
        top_identity_color = top_identity.color or "indigo"
        top_identity_score = identity_counts[top_identity]
    elif len(selected_habits) == 1:
        # Fallback if filtered to 1 habit but no logs exist yet
        top_identity_name = selected_habits[0].identity.name if selected_habits[0].identity else "Unassigned"
        top_identity_color = selected_habits[0].identity.color if selected_habits[0].identity and selected_habits[0].identity.color else "indigo"

    calendar_data = []
    for week in cal:
        week_data = []
        for day in week:
            if day == 0:
                week_data.append(None)
            else:
                current_date = date(year, month, day)
                week_data.append({
                    'day': day,
                    'date_str': current_date.strftime('%Y-%m-%d'),
                    'display_date': current_date.strftime('%A, %B %d'),
                    'showed_up': current_date.isoformat() in date_habit_logs,
                    'is_today': current_date == today,
                    'dots': list(day_dots.get(current_date.isoformat(), []))[:5]
                })
        calendar_data.append(week_data)

    prev_month = month - 1 if month > 1 else 12
    prev_year = year if month > 1 else year - 1
    next_month = month + 1 if month < 12 else 1
    next_year = year if month < 12 else year + 1

    # Build a clean, JSON-serializable dictionary for the frontend JS
    frontend_day_counts = {}
    for d_str, day_logs in date_habit_logs.items():
        frontend_day_counts[d_str] = {
            log.habit_id: {'count': log_count(log), 'tiny': log.is_tiny} for log in day_logs
        }

    return render_template(
        'habits/calendar.html',
        calendar_data=calendar_data,
        month_name=date(year, month, 1).strftime('%B'),
        year=year, month=month,
        prev_month=prev_month, prev_year=prev_year,
        next_month=next_month, next_year=next_year,
        habits_json=json.dumps(habits_list),
        day_counts_json=json.dumps(frontend_day_counts),
        days_shown_up=days_shown_up,
        times_total=len(logs),
        top_identity_name=top_identity_name,
        top_identity_color=top_identity_color,
        top_identity_score=top_identity_score,
        # 5. Pass data for the UI Dropdown and Tags
        user_all_habits=user_all_habits,
        selected_habits=selected_habits
    )
