"""Shared ESIOS D+1 series, independent of price polling."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import re
from time import monotonic
from typing import Any
from unicodedata import combining, normalize
from zoneinfo import ZoneInfo


_MADRID = ZoneInfo("Europe/Madrid")
_DAY = timedelta(days=1)
_ENDPOINT = "https://api.esios.ree.es/indicators/"
_SERIES = {1775: "demand_mw", 1777: "wind_mw", 1779: "solar_mw"}
_LABELS = {
    1775: ("demanda", "demand"),
    1777: ("eolica", "wind"),
    1779: ("fotovoltaica", "photovoltaic"),
}
_LIMITS = {1775: (10000, 65000), 1777: (0, 45000), 1779: (0, 65000)}
_MAX_BYTES = 256 * 1024
_RETRY = 300
_AUTH_RETRY = 3600


def _now() -> datetime:
    return datetime.now(_MADRID)


def _require(valid: bool) -> None:
    if not valid:
        raise ValueError("Invalid D+1 data")


def _regular(day: date) -> bool:
    start = datetime.combine(day, time(), _MADRID)
    return start.utcoffset() == (start + _DAY).utcoffset()


def _expected(today: date) -> set[date]:
    return {day for day in (today, today + _DAY) if _regular(day)}


def _text(value: str) -> str:
    return "".join(c for c in normalize("NFD", value.casefold()) if not combining(c))


def _peninsula(row: dict) -> bool:
    return (
        type(row.get("geo_id")) is int
        and row["geo_id"] == 8741
        and _text(row.get("geo_name", "peninsula")) == "peninsula"
    )


def _region(item: dict) -> bool:
    zones = item["geos"]
    return (
        type(zones) is list
        and len(zones) == 1
        and _peninsula(zones[0])
        and type(item.get("geo_id", 8741)) is int
        and item.get("geo_id", 8741) == 8741
        and _text(item.get("geo_name", "peninsula")) == "peninsula"
    )


def _individual(item: dict, key: int) -> bool:
    label = _text(item["name"])
    matches = {
        k for k, words in _LABELS.items() if any(word in label for word in words)
    }
    return (
        type(item["id"]) is int
        and item["id"] == key
        and matches == {key}
        and re.search(r"\bd\s*\+\s*1\b", label) is not None
        and not any(word in label for word in ("h+3", "termica", "thermal"))
    )


def _hourly(indicator: dict, key: int) -> bool:
    """D+1 energy in MWh per single hour equals mean power in MW."""
    (magnitude,) = indicator["magnitud"]
    (interval,) = indicator["tiempo"]
    return (
        _individual(indicator, key)
        and _region(indicator)
        and _text(magnitude["name"]) in {"energia", "energy", "mwh"}
        and _text(interval["name"]) in {"hora", "hour", "horaria", "hourly"}
        and all(indicator.get(field, "MWh") == "MWh" for field in ("unit", "units"))
    )


def series(data: dict, key: int, today: date) -> dict[date, list[float]]:
    """Validate metadata and local timestamps. Exclude each incomplete day."""
    try:
        indicator = data["indicator"]
        _require(_hourly(indicator, key))
        values = indicator["values"]
        _require(type(values) is list and 0 < len(values) <= 50)
        lo, hi = _LIMITS[key]
        dates = {today: {}, today + _DAY: {}}
        invalid = set()
        for row in values:
            stamp = datetime.fromisoformat(row["datetime"])
            day = stamp.date()
            _require(day in dates)
            if not _regular(day):
                continue
            value = row.get("value")
            if (
                stamp.tzinfo is None
                or stamp.utcoffset() != stamp.astimezone(_MADRID).utcoffset()
                or stamp.minute
                or stamp.second
                or stamp.microsecond
                or stamp.hour in dates[day]
                or not _peninsula(row)
                or type(value) not in (int, float)
                or not lo <= value <= hi
            ):
                invalid.add(day)
                continue
            if "datetime_utc" in row:
                try:
                    utc = datetime.fromisoformat(row["datetime_utc"])
                except (TypeError, ValueError):
                    invalid.add(day)
                    continue
                if utc.utcoffset() != timedelta() or stamp != utc:
                    invalid.add(day)
                    continue
            dates[day][stamp.hour] = float(value)
        result = {}
        for day, slots in dates.items():
            if day in invalid or len(slots) != 24:
                continue
            hours = [slots[h] for h in range(24)]
            if key == 1777 and max(hours) <= 100:
                continue
            if key == 1779 and (
                max(hours[9:18]) <= 500 or max(*hours[:5], hours[23]) > 0.5
            ):
                continue
            result[day] = hours
        return result
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
        return {}


def _metadata(data, key, today, info):
    """Emit only bounded structural counts, known codes and fixed decisions."""
    if type(data) is not dict or type(data.get("indicator")) is not dict:
        return "format"
    item = data["indicator"]
    rows = item.get("values")
    if type(rows) is not list:
        return "format"
    if len(rows) <= 500:
        info["row_count"] = len(rows)
    else:
        return "size"
    zones = item.get("geos", [])
    geo_ids = set()
    for row in [item, *(zones if type(zones) is list else []), *rows]:
        if type(row) is dict:
            geo = row.get("geo_id")
            if type(geo) is int and geo in (3, 8741, 8742, 8743, 8744, 8745):
                geo_ids.add(geo)
    info["geo_ids"] = sorted(geo_ids)
    for field, attr in (("magnitud", "magnitude_id"), ("tiempo", "time_id")):
        fields = item.get(field)
        if type(fields) is list and len(fields) == 1 and type(fields[0]) is dict:
            code = fields[0].get("id")
            if type(code) is int and 0 < code <= 1000:
                info[attr] = code
    try:
        if len(rows) > 1:
            stamps = [datetime.fromisoformat(r["datetime"]) for r in rows]
            intervals = (
                {(b - a).total_seconds() for a, b in zip(stamps, stamps[1:])}
                if all(stamp.tzinfo for stamp in stamps)
                else set()
            )
            if intervals in ({900}, {3600}):
                info["step_minutes"] = int(intervals.pop() / 60)
            if info.get("step_minutes") == 15 and len(rows) % 4 == 0:
                info["repeated_quarters"] = all(
                    type(r["value"]) in (int, float)
                    and r["value"] == rows[i // 4 * 4]["value"]
                    for i, r in enumerate(rows)
                )
        magnitude = _text(item["magnitud"][0]["name"])
        if magnitude in ("energia", "energy", "mwh"):
            info["unit"] = "MWh"
        elif magnitude in ("potencia", "power", "mw"):
            info["unit"] = "MW"
        if not _individual(item, key):
            return "indicator"
        if geo_ids != {8741} or not _region(item):
            return "region"
        if info.get("unit") != "MWh" or item.get("unit", "MWh") != "MWh":
            return "unit"
        if info.get("step_minutes", 60) != 60:
            return "cadence"
        if not _hourly(item, key):
            return "metadata"
        if not rows:
            return "unpublished"
        if any(
            datetime.fromisoformat(row["datetime"]).date() not in (today, today + _DAY)
            for row in rows
        ):
            return "date"
        return "values"
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
        return "format"


def _retry_after(raw: str | None) -> float:
    if not raw or len(raw) > 100:
        return _RETRY
    try:
        wait = (
            int(raw)
            if raw.isdecimal()
            else (parsedate_to_datetime(raw) - _now()).total_seconds()
        )
        return max(_RETRY, min(30 * 86400, wait))
    except (TypeError, ValueError, OverflowError):
        return _RETRY


def _unique(items):
    result = dict(items)
    _require(len(result) == len(items))
    return result


class _Refused(Exception):
    """Provider rejection. No response strings or request parameters escape."""

    def __init__(self, delay, clear=False):
        super().__init__()
        self.delay = delay
        self.clear = clear


async def _fetch(session, token, today, active, checks):
    """At most three sequential requests. Stop immediately on loss of access."""
    params = {"start_date": f"{today}T00:00", "end_date": f"{today + _DAY}T23:59"}
    headers = {
        "Accept": "application/json",
        "Accept-Encoding": "identity",
        "x-api-key": token,
    }
    rows = {}
    for key, name in _SERIES.items():
        _require(active())
        info = checks[str(key)] = {"verdict": "network"}
        async with session.get(
            f"{_ENDPOINT}{key}",
            params=params,
            headers=headers,
            allow_redirects=False,
            auto_decompress=False,
            timeout=5,
        ) as response:
            if type(response.status) is int and 100 <= response.status <= 599:
                info["status"] = response.status
            info["verdict"] = "http"
            if response.status in (401, 403):
                raise _Refused(_AUTH_RETRY, clear=True)
            if response.status == 429:
                raise _Refused(_retry_after(response.headers.get("Retry-After")))
            _require(active())
            _require(
                response.status == 200
                and response.headers.get("Content-Encoding") in (None, "identity")
            )
            info["verdict"] = "size"
            _require(
                response.content_length is None
                or 0 < response.content_length <= _MAX_BYTES
            )
            raw = bytearray()
            async for chunk in response.content.iter_chunked(16 * 1024):
                _require(active() and len(raw) + len(chunk) <= _MAX_BYTES)
                raw.extend(chunk)
            _require(
                response.content_length is None or response.content_length == len(raw)
            )
        _require(active())
        info["verdict"] = "format"
        data = json.loads(raw, object_pairs_hook=_unique)
        info["verdict"] = _metadata(data, key, today, info)
        _require(info["verdict"] not in ("format", "size"))
        values = series(data, key, today)
        if values:
            info["verdict"] = "ok" if values.keys() == _expected(today) else "partial"
        for day, hours in values.items():
            rows.setdefault(day.isoformat(), {})[name] = hours
    return {day: row for day, row in rows.items() if len(row) == len(_SERIES)}


def _response(days=None, checks=None):
    response = {
        "schema": 1,
        "timezone": "Europe/Madrid",
        "unit": "MW",
        "days": deepcopy(days or {}),
    }
    if checks:
        response["checks"] = deepcopy(checks)
    return response


class Forecast:
    """An integration-local cache. Access is resolved anew for every caller."""

    def __init__(self, access: Callable[[], tuple[Any, str] | None], session: Callable):
        self._access = access
        self._session = session
        self._lock = asyncio.Lock()
        self._refusals: dict[bytes, float] = {}
        self._scope = None
        self._date = None
        self._days = {}
        self._checks = {}
        self._until = 0.0

    def _reset(self, scope=None):
        self._scope = scope
        self._date = None
        self._days = {}
        self._checks = {}
        self._until = 0.0

    def _rollover(self, today: date) -> None:
        """Retain yesterday's validated D+1 within the same access scope."""
        self._date = today
        self._days = {
            day.isoformat(): self._days[day.isoformat()]
            for day in _expected(today)
            if day.isoformat() in self._days
        }
        self._checks = {}

    def current_hour(self) -> dict[str, float]:
        """Project the validated Madrid day without waiting for a network request."""
        access = self._access()
        if access is None or self._scope != (
            access[0],
            sha256(access[1].encode()).digest(),
        ):
            return {}
        now = _now()
        day = self._days.get(now.date().isoformat())
        if not day:
            return {}
        demand = day["demand_mw"][now.hour]
        wind = day["wind_mw"][now.hour]
        solar = day["solar_mw"][now.hour]
        return {
            "forecast_demand": demand,
            "forecast_wind": wind,
            "forecast_solar": solar,
            "forecast_residual_load": demand - wind - solar,
        }

    async def read(self, *, sensor_demand: Callable[[], bool] | None = None) -> dict:
        """Return validated public values only. Never log upstream exceptions."""
        async with self._lock:
            # The last sensor can disappear while an action owns the lock.
            if sensor_demand is not None and not sensor_demand():
                return _response()
            access = self._access()
            if access is None:
                self._reset()
                return _response()
            owner, token = access
            # Keep neither the credential nor a reference to the config entry.
            digest = sha256(token.encode()).digest()
            scope = (owner, digest)
            if scope != self._scope:
                self._reset(scope)
            today = _now().date()
            if today != self._date:
                self._rollover(today)

            def active():
                return _now().date() == today and self._access() == access

            now = monotonic()
            self._refusals = {
                key: end for key, end in self._refusals.items() if end > now
            }
            if (
                digest in self._refusals
                or now < self._until
                or (
                    sensor_demand is not None
                    and (not _regular(today) or today.isoformat() in self._days)
                )
                or all(d.isoformat() in self._days for d in _expected(today))
            ):
                return _response(self._days, self._checks)

            # Reserve the pause before awaiting, including caller cancellation.
            self._until = monotonic() + _RETRY
            self._checks = {}
            try:
                async with asyncio.timeout(16):
                    days = await _fetch(
                        self._session(), token, today, active, self._checks
                    )
                self._days.update(days)
            except _Refused as refusal:
                if refusal.clear:
                    self._days = {}
                # Provider limits follow the credential through entry reloads.
                if len(self._refusals) >= 32:
                    del self._refusals[min(self._refusals, key=self._refusals.get)]
                self._refusals[digest] = monotonic() + refusal.delay
            except asyncio.CancelledError:
                raise
            except Exception:
                # The optional feed must not leak headers, provider text or
                # exception representations through service results or logs.
                pass
            if self._access() != access:
                self._reset()
                return _response()
            if (current := _now().date()) != today:
                self._rollover(current)
            return _response(self._days, self._checks)
