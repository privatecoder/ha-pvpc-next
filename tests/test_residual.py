"""Offline checks for the optional D+1 response. No credentials or live I/O."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from importlib.util import module_from_spec, spec_from_file_location
import json
import logging
from pathlib import Path
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo


COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "pvpc_next"
MADRID = ZoneInfo("Europe/Madrid")
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
NOW = datetime(2027, 1, 7, 11, 12, tzinfo=MADRID)
NAMES = {1775: "demanda", 1777: "eólica", 1779: "fotovoltaica"}
KEYS = {1775: "demand_mw", 1777: "wind_mw", 1779: "solar_mw"}
EMPTY = {"schema": 1, "timezone": "Europe/Madrid", "unit": "MW", "days": {}}


def module():
    spec = spec_from_file_location("forecast_test_subject", COMPONENT / "residual.py")
    subject = module_from_spec(spec)
    spec.loader.exec_module(subject)
    return subject


def value(indicator, hour):
    return {1775: 25000 + 100 * hour, 1777: 4700, 1779: 11000 if 9 <= hour < 18 else 0}[
        indicator
    ]


def payload(indicator=1775, today=NOW.date(), days=2):
    midnight = datetime.combine(today, datetime.min.time(), MADRID)
    stamp = midnight.astimezone(timezone.utc)
    rows = []
    while stamp < midnight + days * DAY:
        local = stamp.astimezone(MADRID)
        rows.append(
            dict(
                datetime=local.isoformat(),
                datetime_utc=stamp.isoformat(),
                value=value(indicator, local.hour),
                geo_id=8741,
                geo_name="Península",
            )
        )
        stamp += HOUR
    return {
        "indicator": dict(
            id=indicator,
            name="Previsión diaria D+1 " + NAMES[indicator],
            magnitud=[dict(name="Energía")],
            tiempo=[dict(name="Hora")],
            geos=[dict(geo_id=8741, geo_name="Península")],
            values=rows,
        )
    }


class Subject(unittest.TestCase):
    def setUp(self):
        self.assertTrue(
            (COMPONENT / "residual.py").is_file(), "D+1 response is missing"
        )
        self.s = module()
        self.today = NOW.date()


class Validation(Subject):
    def test_exact_days_in_madrid_and_hourly_means(self):
        for day in (self.today, datetime(2027, 6, 15).date()):
            for key in NAMES:
                result = self.s.series(payload(key, day), key, day)
                self.assertEqual(set(result), {day, day + DAY})
                self.assertEqual(result[day], [float(value(key, h)) for h in range(24)])

    def test_one_unpublished_day_is_empty_and_partial_days_are_never_combined(self):
        data = payload()
        data["indicator"]["values"].pop()
        self.assertEqual(set(self.s.series(data, 1775, self.today)), {self.today})
        data["indicator"]["values"][0] = deepcopy(data["indicator"]["values"][1])
        self.assertFalse(self.s.series(data, 1775, self.today))

    def test_only_the_dst_day_is_excluded(self):
        for d in (datetime(2027, 3, 28).date(), datetime(2027, 10, 31).date()):
            for start in (d - DAY, d):
                result = self.s.series(payload(today=start), 1775, start)
                self.assertEqual(set(result), {start, start + DAY} - {d})

    def test_wrong_indicator_area_unit_or_timebase(self):
        for key, wrong in [
            ("id", 1777),
            ("id", 1775.0),
            ("geos", []),
            ("geos", [dict(geo_id=8742, geo_name="Canarias")]),
            ("geos", [dict(geo_id=8741, geo_name="Canarias")]),
            ("name", "Previsión intradiaria H+3 demanda"),
            ("name", "Previsión diaria D+1 fotovoltaica"),
            ("magnitud", [dict(name="Precio")]),
            ("unit", "kWh"),
            ("tiempo", [dict(name="Cuarto de hora")]),
        ]:
            data = payload()
            data["indicator"][key] = wrong
            with self.subTest(key=key):
                self.assertFalse(self.s.series(data, 1775, self.today))

    def test_wrong_value_timestamp_and_mixed_geography(self):
        for key, wrong in [
            ("value", True),
            ("value", -1),
            ("value", float("nan")),
            ("value", float("inf")),
            ("value", "25000"),
            ("value", 5e8),
            ("geo_id", 8743),
            ("geo_name", "Canarias"),
            ("datetime", "2027-01-07T00:00:00+02:00"),
            ("datetime", "2027-01-07T00:01:00+01:00"),
            ("datetime", "2027-01-07T00:00:00"),
            ("datetime_utc", NOW.isoformat()),
        ]:
            data = payload()
            data["indicator"]["values"][0][key] = wrong
            with self.subTest(key=key):
                self.assertNotIn(self.today, self.s.series(data, 1775, self.today))

    def test_stale_data_mixed_with_valid_hours_rejects_response(self):
        data = payload()
        data["indicator"]["values"].append(
            payload(today=self.today - DAY)["indicator"]["values"][0]
        )
        self.assertFalse(self.s.series(data, 1775, self.today))

    def test_no_accidental_quarter_hour_sums_or_repeated_hours(self):
        data = payload()
        data["indicator"]["values"] *= 4
        self.assertFalse(self.s.series(data, 1775, self.today))

    def test_malformed_responses_are_empty(self):
        for data in (None, [], {}, True, {"indicator": []}, {"indicator": None}):
            self.assertFalse(self.s.series(data, 1775, self.today))

    def test_composite_forecasts_do_not_replace_individual_series(self):
        for name in (
            "D+1 wind and photovoltaic",
            "D+1 eólica y demanda",
            "D+1 wind and solar thermal",
            "D+1 eólica más fotovoltaica",
        ):
            data = payload(1777)
            data["indicator"]["name"] = name
            with self.subTest(name=name):
                self.assertEqual(self.s.series(data, 1777, self.today), {})

    def test_reject_contradictory_region_claims(self):
        for location in ("geo_id", "geo_name"):
            data = payload()
            data["indicator"][location] = 8742 if location == "geo_id" else "Canarias"
            with self.subTest(location=location):
                self.assertEqual(self.s.series(data, 1775, self.today), {})

    def test_malformed_provider_metadata_returns_empty_series(self):
        data = payload()
        data["indicator"]["magnitud"] = None
        self.assertEqual(self.s.series(data, 1775, self.today), {})


class Reply:
    def __init__(self, data, status=200, retry=None):
        self.body = data if type(data) is bytes else json.dumps(data).encode()
        self.status = status
        self.headers = {"Retry-After": retry} if retry else {}
        self.content = self
        self.content_length = len(self.body)
        self.effect = None

    async def __aenter__(self):
        await asyncio.sleep(0)
        if self.effect:
            self.effect()
        return self

    async def __aexit__(self, *exc):
        return False

    async def iter_chunked(self, size):
        for at in range(0, len(self.body), size):
            await asyncio.sleep(0)
            yield self.body[at : at + size]


class Session:
    def __init__(self, owner):
        self.owner = owner
        self.calls = []
        self.failure = None
        self.days = 2
        self.replies = {}

    def get(self, url, **kw):
        ident = int(url.split("?", 1)[0].split("/")[-1])
        self.calls.append((url, kw))
        if self.failure:
            raise self.failure
        return self.replies.get(
            ident, Reply(payload(ident, self.owner.now.date(), self.days))
        )


class Feed(unittest.IsolatedAsyncioTestCase):
    async def test_throttle_survives_reload_without_reusing_data(self):
        self.session.replies[1775] = Reply({}, 429, "900")
        await self.feed.read()
        self.access = None
        await self.feed.read()
        self.access = ("replacement", "synthetic-only")
        self.seconds += 301
        self.assertEqual(await self.feed.read(), EMPTY)
        self.assertEqual(len(self.session.calls), 1)
        self.access = ("replacement", "rotated")
        await self.feed.read()
        self.assertEqual(len(self.session.calls), 2)

    async def test_refusal_arrives_at_midnight(self):
        reply = Reply({}, 403)
        reply.effect = lambda: setattr(self, "now", self.now + DAY)
        self.session.replies[1775] = reply
        await self.feed.read()
        self.seconds += 301
        await self.feed.read()
        self.assertEqual(len(self.session.calls), 1)

    async def test_midnight_preserves_valid_forecast_during_cooldown(self):
        self.now = NOW.replace(hour=23, minute=58)
        cached = await self.feed.read()
        self.now += timedelta(minutes=3)
        self.seconds += 180
        result = await self.feed.read()
        self.assertEqual(result["days"], {"2027-01-08": cached["days"]["2027-01-08"]})
        self.assertEqual(len(self.session.calls), 3)

    async def test_dst_window_is_complete_with_one_regular_day(self):
        self.now = NOW.replace(month=3, day=27)
        await self.feed.read()
        self.seconds += 301
        result = await self.feed.read()
        self.assertEqual(len(self.session.calls), 3)
        self.assertEqual(list(result["days"]), ["2027-03-27"])
        self.assertEqual(result["checks"]["1775"]["verdict"], "ok")

    async def test_mixed_timezone_metadata_does_not_hide_valid_day(self):
        data = payload()
        data["indicator"]["values"][0]["datetime"] = "2027-01-07T00:00:00"
        self.session.replies[1775] = Reply(data)
        result = await self.feed.read()
        self.assertEqual(list(result["days"]), ["2027-01-08"])
        self.assertEqual(result["checks"]["1775"]["verdict"], "partial")

    async def test_timeout_budget_allows_three_sequential_requests(self):
        with patch.object(asyncio, "timeout", wraps=asyncio.timeout) as budget:
            await self.feed.read()
        self.assertGreater(
            budget.call_args.args[0],
            sum(opts["timeout"] for _, opts in self.session.calls),
        )

    def test_numeric_retry_after_is_clamped(self):
        self.assertEqual(self.s._retry_after("9" * 20), 30 * 86400)

    def setUp(self):
        self.assertTrue(
            (COMPONENT / "residual.py").is_file(), "D+1 response is missing"
        )
        self.s = module()
        self.now = NOW
        self.seconds = 0
        self.access = ("first", "synthetic-only")
        self.session = Session(self)
        self.feed = self.s.Forecast(lambda: self.access, lambda: self.session)
        clock = patch.object(self.s, "_now", lambda: self.now)
        elapsed = patch.object(self.s, "monotonic", lambda: self.seconds)
        for obj in (clock, elapsed):
            obj.start()
            self.addCleanup(obj.stop)

    async def test_no_configuration_means_no_access(self):
        self.access = None
        self.assertEqual(await self.feed.read(), EMPTY)
        self.assertFalse(self.session.calls)

    async def test_parameterless_requests_and_isolated_cache(self):
        response = await self.feed.read()
        days = response["days"]
        self.assertEqual(set(days), {"2027-01-07", "2027-01-08"})
        self.assertEqual(set(days["2027-01-07"]), set(KEYS.values()))
        self.assertNotIn(self.access[1], json.dumps(response))
        self.assertEqual(len(self.session.calls), 3)
        for (url, opts), key in zip(self.session.calls, NAMES):
            self.assertEqual(
                url.split("?", 1)[0], f"https://api.esios.ree.es/indicators/{key}"
            )
            self.assertNotIn(self.access[1], url)
            self.assertIs(opts["allow_redirects"], False)
            self.assertIsNot(opts.get("ssl", True), False)
            self.assertEqual(opts["headers"]["x-api-key"], self.access[1])
            self.assertNotIn("Cookie", opts["headers"])
        days["2027-01-07"]["wind_mw"][0] = -1
        self.seconds += 700
        repeat = await self.feed.read()
        self.assertEqual(repeat["days"]["2027-01-07"]["wind_mw"][0], 4700)
        self.assertEqual(len(self.session.calls), 3)

    async def test_concurrent_calls_are_coalesced(self):
        results = await asyncio.gather(*(self.feed.read() for _ in range(12)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(len(self.session.calls), 3)

    async def test_revocation_before_cache_and_during_await(self):
        await self.feed.read()
        self.access = None
        self.assertEqual(await self.feed.read(), EMPTY)
        self.access = ("second", "isolated")
        self.session.calls.clear()
        reply = Reply(payload())
        reply.effect = lambda: setattr(self, "access", None)
        self.session.replies[1775] = reply
        self.assertEqual(await self.feed.read(), EMPTY)
        self.assertEqual(len(self.session.calls), 1)

    async def test_entry_change_or_rotation_forces_new_requests(self):
        await self.feed.read()
        self.session.days = 1
        self.access = ("first", "rotated")
        self.assertEqual(len((await self.feed.read())["days"]), 1)
        self.access = ("second", "rotated")
        self.session.days = 2
        self.assertEqual(len((await self.feed.read())["days"]), 2)
        self.assertEqual(len(self.session.calls), 9)

    async def test_day_rollover_on_cached_response(self):
        await self.feed.read()
        self.now += DAY
        self.seconds += 86400
        again = await self.feed.read()
        self.assertEqual(set(again["days"]), {"2027-01-08", "2027-01-09"})
        self.assertEqual(len(self.session.calls), 6)

    async def test_day_rollover_during_request(self):
        reply = Reply(payload())
        reply.effect = lambda: setattr(self, "now", self.now + DAY)
        self.session.replies[1775] = reply
        self.assertEqual(await self.feed.read(), EMPTY)
        self.assertEqual(len(self.session.calls), 1)

    async def test_missing_publication_then_refresh(self):
        self.session.days = 1
        self.assertEqual(len((await self.feed.read())["days"]), 1)
        self.session.days = 2
        self.seconds += 299
        self.assertEqual(len((await self.feed.read())["days"]), 1)
        self.assertEqual(len(self.session.calls), 3)
        self.seconds += 2
        self.assertEqual(len((await self.feed.read())["days"]), 2)
        self.assertEqual(len(self.session.calls), 6)

    async def test_only_complete_intersection_of_all_indicators(self):
        wind = payload(1777)
        wind["indicator"]["values"].pop()
        self.session.replies[1777] = Reply(wind)
        self.assertEqual(set((await self.feed.read())["days"]), {"2027-01-07"})

    async def test_aborts_redirect_and_malformed_or_oversize_response(self):
        for reply in (Reply({}, 302), Reply(b"[]"), Reply(b"{"), Reply(b" " * 500000)):
            self.seconds += 600
            self.session.calls.clear()
            self.session.replies[1775] = reply
            self.assertEqual((await self.feed.read())["days"], {})
            self.assertEqual(len(self.session.calls), 1)
        self.seconds += 600
        reply = Reply(b" " * 500000)
        reply.content_length = None
        self.session.replies[1775] = reply
        self.assertEqual((await self.feed.read())["days"], {})

    async def test_sanitized_timeout_debounced(self):
        self.session.failure = TimeoutError(self.access[1])
        with self.assertNoLogs(level=logging.DEBUG):
            self.assertEqual((await self.feed.read())["days"], {})
            self.assertEqual((await self.feed.read())["days"], {})
        self.assertEqual(len(self.session.calls), 1)

    async def test_cancelled_error_propagates(self):
        self.session.failure = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.feed.read()

    async def test_auth_failure_has_extended_backoff(self):
        for code in (401, 403):
            self.seconds += 7200
            self.session.calls.clear()
            self.session.replies[1775] = Reply({}, code)
            self.assertEqual((await self.feed.read())["days"], {})
            self.seconds += 600
            self.assertEqual((await self.feed.read())["days"], {})
            self.assertEqual(len(self.session.calls), 1)

    async def test_rate_limit_retry_after_delta_or_date(self):
        for retry in (
            "900",
            format_datetime(self.now.astimezone(timezone.utc) + timedelta(seconds=900)),
        ):
            self.seconds += 7200
            self.session.calls.clear()
            self.session.replies[1775] = Reply({}, 429, retry)
            self.assertEqual((await self.feed.read())["days"], {})
            self.seconds += 899
            self.assertEqual((await self.feed.read())["days"], {})
            self.assertEqual(len(self.session.calls), 1)
            self.seconds += 2
            await self.feed.read()
            self.assertEqual(len(self.session.calls), 2)

    async def test_limited_checks_for_each_fetched_indicator(self):
        for key in NAMES:
            data = payload(key)
            data["indicator"]["magnitud"][0]["id"] = 21
            data["indicator"]["tiempo"][0]["id"] = 4
            self.session.replies[key] = Reply(data)
        answer = await self.feed.read()
        self.assertIn("checks", answer)
        self.assertEqual(set(answer["checks"]), {"1775", "1777", "1779"})
        for check in answer["checks"].values():
            self.assertEqual(check["status"], 200)
            self.assertEqual(check["row_count"], 48)
            self.assertEqual(check["step_minutes"], 60)
            self.assertEqual(check["geo_ids"], [8741])
            self.assertEqual(check["magnitude_id"], 21)
            self.assertEqual(check["time_id"], 4)
            self.assertEqual(check["unit"], "MWh")
            self.assertEqual(check["verdict"], "ok")
        answer["checks"]["1775"]["geo_ids"].append(1)
        self.assertEqual((await self.feed.read())["checks"]["1775"]["geo_ids"], [8741])

    async def test_diagnostics_never_echo_provider_strings_or_unknown_ids(self):
        sentinel = "not-a-public-field"
        data = payload()
        i = data["indicator"]
        i["id"] = 9_999_999
        i["name"] = i["unit"] = sentinel
        i["geos"] = [{"geo_id": 9_999_999, "geo_name": sentinel}]
        i["magnitud"] = [{"id": True, "name": sentinel}]
        i["tiempo"] = [{"id": 9_999_999, "name": sentinel}]
        self.session.replies[1775] = Reply(data)
        response = await self.feed.read()
        self.assertEqual(response["days"], {})
        self.assertIn("checks", response)
        self.assertEqual(len(response["checks"]), 3)
        check = response["checks"]["1775"]
        self.assertEqual(check["verdict"], "indicator")
        self.assertNotIn(sentinel, json.dumps(response))
        self.assertNotIn("9999999", json.dumps(response))
        self.assertNotIn("magnitude_id", check)

    async def test_subhourly_cadence_is_diagnosed_without_unverified_aggregation(self):
        data = payload()
        quarters = []
        for slot in data["indicator"]["values"]:
            for offset in range(0, 60, 15):
                record = slot.copy()
                for key in ["datetime", "datetime_utc"]:
                    record[key] = (
                        datetime.fromisoformat(slot[key]) + timedelta(minutes=offset)
                    ).isoformat()
                quarters.append(record)
        data["indicator"]["values"] = quarters
        self.session.replies[1775] = Reply(data)
        response = await self.feed.read()
        self.assertEqual(response["days"], {})
        self.assertIn("checks", response)
        meta = response["checks"]["1775"]
        self.assertEqual(meta["row_count"], 192)
        self.assertEqual(meta["step_minutes"], 15)
        self.assertEqual(meta["verdict"], "cadence")
        self.assertTrue(meta["repeated_quarters"])

    async def test_http_diagnostic_is_public_and_bounded(self):
        self.session.replies[1775] = Reply({"error": "do-not-echo"}, 401)
        response = await self.feed.read()
        self.assertIn("checks", response)
        self.assertEqual(
            response["checks"], {"1775": {"status": 401, "verdict": "http"}}
        )
        self.assertNotIn("do-not-echo", json.dumps(response))

    async def test_unreasonable_retry_after_is_safely_bounded(self):
        self.seconds = 0.1
        self.session.replies[1775] = Reply({}, 429, "9" * 500)
        response = await self.feed.read()
        self.assertEqual(response["days"], {})
        self.assertEqual(response["checks"]["1775"]["status"], 429)

    async def test_rate_limit_survives_midnight_without_stale_values(self):
        self.session.replies[1775] = Reply({}, 429, "900")
        self.assertFalse((await self.feed.read())["days"])
        self.now += DAY
        self.seconds += 601
        response = await self.feed.read()
        self.assertEqual(response, EMPTY)
        self.assertEqual(len(self.session.calls), 1)

    async def test_cached_day_is_withdrawn_on_provider_denial(self):
        self.session.days = 1
        self.assertEqual(len((await self.feed.read())["days"]), 1)
        self.seconds += 301
        self.session.replies[1777] = Reply({}, 403)
        self.assertEqual((await self.feed.read())["days"], {})
        self.assertEqual(len(self.session.calls), 5)

    async def test_either_complete_day_survives_data_lag(self):
        for ident in NAMES:
            item = payload(ident)
            item["indicator"]["values"].pop(0)
            self.session.replies[ident] = Reply(item)
        response = await self.feed.read()
        self.assertEqual(set(response["days"]), {"2027-01-08"})
        self.assertEqual(response["checks"]["1775"]["verdict"], "partial")


async def test_schema_through_ha_service_registry(hass):
    """Exercise the action, access check, HTTP adapter and cache together."""
    import pytest
    import voluptuous as vol
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.const import CONF_API_TOKEN
    from types import SimpleNamespace
    from custom_components.pvpc_next import async_setup, residual, services
    from custom_components.pvpc_next.const import (
        ATTR_ENABLE_PRIVATE_API,
        DEFAULT_TARIFF,
        DOMAIN,
    )

    marker = "synthetic-forecast-only"
    api = SimpleNamespace(using_private_api=True, tariff=DEFAULT_TARIFF)
    sample = SimpleNamespace(
        entry_id="test",
        state=ConfigEntryState.LOADED,
        disabled_by=None,
        runtime_data=SimpleNamespace(api=api),
        data={CONF_API_TOKEN: marker, ATTR_ENABLE_PRIVATE_API: True},
        options={},
    )
    session = Session(SimpleNamespace(now=NOW))

    async def call(data):
        return await hass.services.async_call(
            DOMAIN, "get_residual_forecast", data, blocking=True, return_response=True
        )

    with (
        patch.object(hass.config_entries, "async_entries", return_value=[sample]),
        patch.object(services, "async_get_clientsession", return_value=session),
        patch.object(residual, "_now", return_value=NOW),
    ):
        assert await async_setup(hass, {})
        with pytest.raises(vol.Invalid):
            await call({"indicator": 1775})
        assert not session.calls
        answer = await call({})
        assert set(answer) == {*EMPTY, "checks"}
        assert answer["schema"] == 1
        assert answer["timezone"] == "Europe/Madrid"
        assert answer["unit"] == "MW"
        assert set(answer["checks"]) == {"1775", "1777", "1779"}
        assert len(answer["days"]) == 2
        assert marker not in json.dumps(answer)
        assert await call({}) == answer
        sample.options[ATTR_ENABLE_PRIVATE_API] = False
        assert await call({}) == EMPTY
        assert len(session.calls) == 3


if __name__ == "__main__":
    unittest.main()
