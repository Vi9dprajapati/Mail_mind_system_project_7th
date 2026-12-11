"""
Classification run ka progress + lock (cache me; settings me Redis CACHES zaroori hai
taaki web server aur Celery worker dono ek hi state dekhein).
"""

from datetime import datetime, timezone as dt_timezone

from django.core.cache import cache

STATE_TTL = 60 * 60 * 24      # 24 ghante
QUEUED_STALE_SECONDS = 300    # itni der queued rahe to maan lo worker band hai


def lock_key(user_id):
    return f"mailmind:classification:user:{user_id}"


def state_key(user_id):
    return f"mailmind:classification:state:{user_id}"


def now_iso():
    return datetime.now(dt_timezone.utc).isoformat()


def seconds_since(iso_value):
    if not iso_value:
        return None
    try:
        then = datetime.fromisoformat(iso_value)
        return max(0.0, (datetime.now(dt_timezone.utc) - then).total_seconds())
    except (TypeError, ValueError):
        return None


def get_state(user_id):
    try:
        return dict(cache.get(state_key(user_id)) or {})
    except Exception:
        return {}


def set_state(user_id, **fields):
    try:
        state = get_state(user_id)
        state.update(fields)
        cache.set(state_key(user_id), state, STATE_TTL)
        return state
    except Exception:
        return fields


def is_running(user_id):
    """Task ne lock le rakha hai?  (lock ka timeout crashed task ko apne aap hata deta hai)"""
    try:
        return cache.get(lock_key(user_id)) is not None
    except Exception:
        return False


def is_queued(user_id):
    state = get_state(user_id)
    if state.get("status") != "queued":
        return False
    age = seconds_since(state.get("queued_at"))
    return age is not None and age < QUEUED_STALE_SECONDS