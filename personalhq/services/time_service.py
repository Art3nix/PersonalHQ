"""Utility module for handling timezones and logical date calculations."""

from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone
from flask_login import current_user

def get_utc_now() -> datetime:
    """
    Returns the current absolute time in UTC (Naive).
    USE THIS FOR ALL DATABASE DEFAULTS (logged_at, created_at, start_time).
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)

def get_local_now() -> datetime:
    """
    Returns the current user's wall-clock time. 
    USE FOR UI RENDERING ONLY, NOT FOR DATABASE STORAGE.
    """
    utc_now = datetime.now(timezone.utc)

    tz_str = "UTC"
    try:
        if current_user and current_user.is_authenticated and hasattr(current_user, 'timezone'):
            tz_str = current_user.timezone or "UTC"
    except Exception:
        pass

    try:
        user_zone = ZoneInfo(tz_str)
    except Exception:
        user_zone = ZoneInfo("UTC")

    local_time = utc_now.astimezone(user_zone)
    return local_time.replace(tzinfo=None)

def get_user_zone(user) -> ZoneInfo:
    """The user's time zone, or UTC if it is missing or not a real one."""
    try:
        return ZoneInfo(user.timezone or "UTC")
    except Exception:
        return ZoneInfo("UTC")

def get_logical_today(user):
    """Returns the user's logical date based on their custom reset hour."""
    utc_now = datetime.now(timezone.utc)

    # Convert current UTC to the specific user's local time
    local_now = utc_now.astimezone(get_user_zone(user))

    # Calculate the standard "base" logical date
    if user.day_reset_hour >= 12:
        # An evening reset starts the next day early. It does not make the whole day "yesterday".
        base_date = local_now.date()
        if local_now.hour >= user.day_reset_hour:
            base_date += timedelta(days=1)
    elif local_now.hour < user.day_reset_hour:
        base_date = (local_now - timedelta(days=1)).date()
    else:
        base_date = local_now.date()

    if hasattr(user, 'day_closed_on') and user.day_closed_on == base_date:
        return base_date + timedelta(days=1)

    return base_date

def utc_to_local(utc_dt: datetime) -> datetime:
    """Converts a naive UTC datetime from the database into the user's local naive datetime."""
    if not utc_dt:
        return utc_dt
        
    tz_str = "UTC"
    try:
        if current_user and current_user.is_authenticated and hasattr(current_user, 'timezone'):
            tz_str = current_user.timezone or "UTC"
    except Exception:
        pass

    try:
        user_zone = ZoneInfo(tz_str)
    except Exception:
        user_zone = ZoneInfo("UTC")

    # 1. Inform Python the naive database time is exactly UTC
    aware_utc = utc_dt.replace(tzinfo=timezone.utc)
    
    # 2. Convert it to the user's specific timezone
    local_time = aware_utc.astimezone(user_zone)
    
    # 3. Strip the timezone info again so Jinja's strftime formats it cleanly
    return local_time.replace(tzinfo=None)
