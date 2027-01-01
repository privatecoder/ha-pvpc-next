"""ESIOS API handler for HomeAssistant. PVPC tariff periods."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, UTC
from functools import lru_cache
from typing import Literal, TYPE_CHECKING

from ..pvpc_holidays import get_pvpc_holidays, PVPCError

if TYPE_CHECKING:
    from collections.abc import Callable

HolidaySource = Literal["csv", "python-holidays"]
DEFAULT_HOLIDAY_SOURCE: HolidaySource = "csv"

_PRICE_HOURS_P1_PCB = (10, 11, 12, 13, 18, 19, 20, 21)
_PRICE_HOURS_P2_PCB = (8, 9, 14, 15, 16, 17, 22, 23)
_PRICE_HOURS_P1_CYM = (11, 12, 13, 14, 19, 20, 21, 22)
_PRICE_HOURS_P2_CYM = (8, 9, 10, 15, 16, 17, 18, 23)


@lru_cache(maxsize=32)
def _national_p3_holidays(
    year: int, holiday_source: HolidaySource = DEFAULT_HOLIDAY_SOURCE
) -> set[date]:
    if holiday_source == "csv":
        # A cache miss on an HA timer must never perform synchronous HTTP.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise PVPCError("CSV calendar has not been loaded")
    calendar = get_pvpc_holidays(year, source=holiday_source)
    national = set(calendar)
    # Older releases let the process locale translate the Spanish filter key.
    if isinstance(calendar, dict):
        national.difference_update(
            day for day, label in calendar.items() if label == "Good Friday"
        )
    if holiday_source == "csv":
        # Older holiday releases return only synthetic dates for a wrong year.
        fixed = {date(year, 11, 1), date(year, 12, 6)}
        if not any(d.year == year and d not in fixed for d in national):
            raise PVPCError("CSV calendar lacks dates for the requested year")
    return national


def _is_holiday(day: date, source: HolidaySource) -> bool:
    try:
        return day in _national_p3_holidays(day.year, source)
    except (PVPCError, OSError, LookupError):
        if source != "csv":
            raise
        return day in _national_p3_holidays(day.year, "python-holidays")


def _price_period_key(
    local_ts: datetime,
    zone_ceuta_melilla: bool,
    holiday_source: HolidaySource = DEFAULT_HOLIDAY_SOURCE,
) -> str:
    """Return price period key (P1/P2/P3) for current hour."""
    day = local_ts.date()
    if day.isoweekday() >= 6 or local_ts.hour < 8:
        return "P3"
    if _is_holiday(day, holiday_source):
        return "P3"
    if zone_ceuta_melilla and local_ts.hour in _PRICE_HOURS_P2_CYM:
        return "P2"
    if not zone_ceuta_melilla and local_ts.hour in _PRICE_HOURS_P2_PCB:
        return "P2"
    if zone_ceuta_melilla and local_ts.hour in _PRICE_HOURS_P1_CYM:
        return "P1"
    if not zone_ceuta_melilla and local_ts.hour in _PRICE_HOURS_P1_PCB:
        return "P1"
    return "P2"


def _power_period_key(
    local_ts: datetime,
    _zone_ceuta_melilla: bool,
    holiday_source: HolidaySource = DEFAULT_HOLIDAY_SOURCE,
) -> str:
    """Return power period key (P1/P3) for current hour."""
    day = local_ts.date()
    if day.isoweekday() >= 6 or local_ts.hour < 8:
        return "P3"
    if _is_holiday(day, holiday_source):
        return "P3"
    return "P1"


def _walk_until_change(
    key_fn: Callable[[datetime, bool, HolidaySource], str],
    local_ts: datetime,
    zone_ceuta_melilla: bool,
    holiday_source: HolidaySource,
) -> tuple[str, str, timedelta]:
    """Advance one hour at a time until the period key changes."""
    current_period = key_fn(local_ts, zone_ceuta_melilla, holiday_source)
    delta = timedelta(hours=1)
    while (
        next_period := key_fn(local_ts + delta, zone_ceuta_melilla, holiday_source)
    ) == current_period:
        delta += timedelta(hours=1)
    if local_ts.tzinfo is not None:
        # The period boundary uses wall time, the countdown uses elapsed time.
        delta = (local_ts + delta).astimezone(UTC) - local_ts.astimezone(UTC)
    return current_period, next_period, delta


def get_current_and_next_price_periods(
    local_ts: datetime,
    zone_ceuta_melilla: bool,
    holiday_source: HolidaySource = DEFAULT_HOLIDAY_SOURCE,
) -> tuple[str, str, timedelta]:
    """Get price periods for PVPC 2.0TD."""
    return _walk_until_change(
        _price_period_key, local_ts, zone_ceuta_melilla, holiday_source
    )


def get_current_and_next_power_periods(
    local_ts: datetime,
    zone_ceuta_melilla: bool,
    holiday_source: HolidaySource = DEFAULT_HOLIDAY_SOURCE,
) -> tuple[str, str, timedelta]:
    """Get power periods for PVPC 2.0TD."""
    return _walk_until_change(
        _power_period_key, local_ts, zone_ceuta_melilla, holiday_source
    )


def get_current_and_next_tariff_periods(
    local_ts: datetime,
    zone_ceuta_melilla: bool,
    holiday_source: HolidaySource = DEFAULT_HOLIDAY_SOURCE,
) -> tuple[str, str, timedelta]:
    """Backward compatible price-periods helper."""
    return get_current_and_next_price_periods(
        local_ts, zone_ceuta_melilla, holiday_source
    )
