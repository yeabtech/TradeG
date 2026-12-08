from datetime import datetime, time, timedelta, timezone


# Addis Ababa uses UTC+03:00 year round; a fixed offset also works on Windows,
# where an IANA time-zone database may not be installed.
TRADING_TIMEZONE = timezone(timedelta(hours=3), name="Africa/Addis_Ababa")
TRADING_START = time(7, 30)
TRADING_END = time(21, 0)


def is_trading_window_open(now: datetime) -> bool:
    """The daily XAUUSD trading window in the Manager's local time zone."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local_time = now.astimezone(TRADING_TIMEZONE).time().replace(tzinfo=None)
    return TRADING_START <= local_time < TRADING_END


def next_trading_window_start(now: datetime) -> datetime:
    """Return the next 07:30 Addis Ababa boundary, in UTC for persistence."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local_now = now.astimezone(TRADING_TIMEZONE)
    next_start = datetime.combine(local_now.date(), TRADING_START, TRADING_TIMEZONE)
    if local_now >= next_start:
        next_start += timedelta(days=1)
    return next_start.astimezone(timezone.utc)


def manager_override_is_active(settings, now: datetime) -> bool:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    until = settings.trading_override_until if settings is not None else None
    if settings is None or not settings.trading_enabled or until is None:
        return False
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return now < until
