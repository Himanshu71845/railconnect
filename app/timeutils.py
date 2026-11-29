"""Small time helpers.

* Database timestamps (created_at, expires_at ...) are naive UTC.
* Journey times (train departures) are naive *local railway time* (APP_TIMEZONE).
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def now_local() -> datetime:
    return datetime.now(ZoneInfo(get_settings().app_timezone)).replace(tzinfo=None)
