"""US NYSE trading calendar, Eastern Time DST helpers, and session-aware cache key."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")


def ny_now() -> datetime:
    """Return current timezone-aware datetime in America/New_York."""
    return datetime.now(NY_TZ)


def ny_today_str() -> str:
    """Return current US Eastern calendar date as YYYY-MM-DD."""
    return ny_now().strftime("%Y-%m-%d")


def ny_now_str(fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Return current US Eastern timestamp formatted with strftime."""
    return ny_now().strftime(fmt)


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian algorithm for Easter Sunday."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month, day = divmod(h + el - 7 * m + 114, 31)
    return date(year, month, day + 1)


def is_us_market_holiday(d: date) -> bool:
    """Check all standard NYSE full-day holidays (including MLK, Presidents, Good Friday, Memorial)."""
    m, day, wd = d.month, d.day, d.weekday()
    if (m == 1 and day == 1) or (m == 1 and day == 2 and wd == 0):  # NYSE stays open Fri Dec 31 (Rule 7.2)
        return True
    if m == 1 and wd == 0 and 15 <= day <= 21:  # Martin Luther King Jr. Day
        return True
    if m == 2 and wd == 0 and 15 <= day <= 21:  # Washington's Birthday / Presidents' Day
        return True
    if d == _easter_sunday(d.year) - timedelta(days=2):  # Good Friday
        return True
    if m == 5 and wd == 0 and 25 <= day <= 31:  # Memorial Day
        return True
    if (m == 6 and day == 19) or (m == 6 and day == 18 and wd == 4) or (m == 6 and day == 20 and wd == 0):
        return True
    if (m == 7 and day == 4) or (m == 7 and day == 3 and wd == 4) or (m == 7 and day == 5 and wd == 0):
        return True
    if m == 9 and wd == 0 and 1 <= day <= 7:
        return True
    if m == 11 and wd == 3 and 22 <= day <= 28:
        return True
    if (m == 12 and day == 25) or (m == 12 and day == 24 and wd == 4) or (m == 12 and day == 26 and wd == 0):
        return True
    return False


def is_us_trading_day(d: date | None = None) -> bool:
    target = d or datetime.now(NY_TZ).date()
    return target.weekday() < 5 and not is_us_market_holiday(target)


def prev_ny_trading_day(d: date) -> date:
    cur = d - timedelta(days=1)
    while cur.weekday() >= 5 or is_us_market_holiday(cur):
        cur -= timedelta(days=1)
    return cur


def get_us_session_cache_key(now_ny: datetime | None = None) -> tuple[str, str]:
    """Return (session_date_yyyymmdd, phase) in America/New_York time.

    - Regular US hours (09:30–16:05 ET on trading days): phase='intraday'
    - After 16:05 ET on a trading day: phase='closed' for today
    - Before 09:30 ET, weekends, or NYSE holidays: phase='closed' for most recent completed session
    """
    now = now_ny or datetime.now(NY_TZ)
    d = now.date()
    t = now.time()
    if is_us_trading_day(d):
        if time(9, 30) <= t < time(16, 5):
            return d.strftime("%Y%m%d"), "intraday"
        if t >= time(16, 5):
            return d.strftime("%Y%m%d"), "closed"
        return prev_ny_trading_day(d).strftime("%Y%m%d"), "closed"
    return prev_ny_trading_day(d + timedelta(days=1)).strftime("%Y%m%d"), "closed"
