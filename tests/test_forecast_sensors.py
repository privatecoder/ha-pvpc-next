"""Registry and lifecycle tests for the optional mainland forecast sensors."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.const import CONF_API_TOKEN, STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.pvpc_next import residual, services
from custom_components.pvpc_next.aiopvpc.const import EsiosApiData, KEY_PVPC, TARIFFS
from custom_components.pvpc_next.const import (
    ATTR_ENABLE_PRIVATE_API,
    ATTR_HOLIDAY_SOURCE,
    ATTR_TARIFF,
    DOMAIN,
)
from test_residual import MADRID, NOW, Reply, Session, payload

KEYS = ("forecast_demand", "forecast_wind", "forecast_solar", "forecast_residual_load")


def create_entry(hass, enabled=(), tariff=TARIFFS[0], private=True):
    data = {
        ATTR_TARIFF: tariff,
        ATTR_ENABLE_PRIVATE_API: private,
        ATTR_HOLIDAY_SOURCE: "python-holidays",
    }
    if private:
        data[CONF_API_TOKEN] = "synthetic-only"
    entry = MockConfigEntry(domain=DOMAIN, version=7, data=data, unique_id=tariff)
    entry.add_to_hass(hass)
    for key in enabled:
        er.async_get(hass).async_get_or_create(
            "sensor", DOMAIN, f"{tariff}_{key}", config_entry=entry
        )
    return entry


def entity_id(hass, key, tariff=TARIFFS[0]):
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{tariff}_{key}")


def state(hass, key, tariff=TARIFFS[0]):
    return hass.states.get(entity_id(hass, key, tariff)).state


async def call(hass):
    return await hass.services.async_call(
        DOMAIN, "get_residual_forecast", {}, blocking=True, return_response=True
    )


@pytest.fixture
async def feed(hass, freezer):
    """Run the real platforms with synthetic price and forecast responses."""
    freezer.move_to(NOW)
    session = Session(SimpleNamespace(now=NOW))

    async def price(api, previous, now):
        hour = now.replace(minute=0, second=0, microsecond=0)
        data = EsiosApiData(
            last_update=now,
            data_source="esios",
            sensors={KEY_PVPC: {hour: 0.15}},
            availability={},
        )
        api.process_state_and_attributes(data, KEY_PVPC, now)
        return data

    with (
        patch(
            "custom_components.pvpc_next.coordinator.PVPCData.async_update_all", price
        ),
        patch("custom_components.pvpc_next._sync_dependency_log_levels"),
        patch.object(services, "async_get_clientsession", return_value=session),
    ):
        yield session
        for entry in hass.config_entries.async_entries(DOMAIN):
            await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def advance(hass, freezer, feed, when):
    feed.owner.now = when
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


@pytest.mark.parametrize("private", [False, True])
async def test_default_no_forecast_requests(hass, freezer, feed, private):
    await setup(hass, create_entry(hass, private=private))
    for key in KEYS:
        eid = entity_id(hass, key)
        if private:
            assert (
                er.async_get(hass).async_get(eid).disabled_by
                is er.RegistryEntryDisabler.INTEGRATION
            )
            assert hass.states.get(eid) is None
        else:
            assert eid is None
    await advance(hass, freezer, feed, NOW + timedelta(hours=2))
    assert not feed.calls


async def test_english_forecast_names_preserve_existing_registry_entries(hass, feed):
    """Upgrade localized 2.5.0 entries without changing IDs or user overrides."""
    hass.config.language = "de"
    entry = create_entry(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.unique_id}_forecast_demand",
        config_entry=entry,
        suggested_object_id="strombedarfsprognose_festland",
        translation_key="forecast_demand",
        original_name="Strombedarfsprognose Festland",
    )
    registry.async_update_entity(old.entity_id, name="Custom demand")
    await setup(hass, entry)
    for key, name in zip(
        KEYS,
        (
            "Mainland Demand Forecast",
            "Mainland Wind Forecast",
            "Mainland Solar Forecast",
            "Mainland Residual Load Forecast",
        ),
        strict=True,
    ):
        item = registry.async_get(entity_id(hass, key))
        assert item.original_name == name
        assert item.translation_key is None
    upgraded = registry.async_get(old.entity_id)
    assert upgraded.unique_id == old.unique_id
    assert upgraded.name == "Custom demand"
    assert not upgraded.disabled


async def test_current_hour_and_action_use_one_cache(hass, freezer, feed):
    entry = create_entry(hass, KEYS)
    await setup(hass, entry)
    assert len(feed.calls) == 3
    for key, expected in zip(KEYS, [26100, 4700, 11000, 10400], strict=True):
        entity = hass.states.get(entity_id(hass, key))
        assert float(entity.state) == expected
        assert entity.attributes["device_class"] == "power"
        assert entity.attributes["unit_of_measurement"] == "MW"
        assert "state_class" not in entity.attributes
        assert "days" not in entity.attributes
    result = await call(hass)
    assert result["schema"] == 1
    assert set(result["days"][NOW.date().isoformat()]) == {
        "demand_mw",
        "wind_mw",
        "solar_mw",
    }
    await advance(hass, freezer, feed, NOW.replace(hour=12, minute=0, second=2))
    assert float(state(hass, KEYS[3])) == 10500
    await advance(hass, freezer, feed, NOW.replace(day=8, hour=0, minute=0, second=2))
    assert float(state(hass, KEYS[3])) == 20300
    assert len(feed.calls) == 3
    assert await hass.config_entries.async_unload(entry.entry_id)
    await advance(hass, freezer, feed, NOW + timedelta(days=3))
    assert len(feed.calls) == 3


async def test_two_tariffs_and_single_registry_activation(hass, freezer, feed):
    first = create_entry(hass, [KEYS[0]])
    second = create_entry(hass, [KEYS[2]], TARIFFS[1])
    await setup(hass, first)
    assert float(state(hass, KEYS[0])) == 26100
    assert float(state(hass, KEYS[2], TARIFFS[1])) == 11000
    assert hass.states.get(entity_id(hass, KEYS[2])) is None
    assert len(feed.calls) == 3
    assert await hass.config_entries.async_unload(first.entry_id)
    await hass.async_block_till_done()
    # Removing the selected owner invalidates the credential-scoped cache.
    assert len(feed.calls) == 6
    assert float(state(hass, KEYS[2], TARIFFS[1])) == 11000
    assert await hass.config_entries.async_unload(second.entry_id)
    await advance(hass, freezer, feed, NOW + timedelta(days=3))
    assert len(feed.calls) == 6


async def test_registry_disabling_last_sensor_keeps_action(hass, freezer, feed):
    entry = create_entry(hass)
    await setup(hass, entry)
    registry = er.async_get(hass)
    eid = entity_id(hass, KEYS[1])
    registry.async_update_entity(eid, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(state(hass, KEYS[1])) == 4700
    assert len(feed.calls) == 3
    registry.async_update_entity(eid, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert hass.states.get(eid) is None
    hub = services.forecast_hub(hass)
    assert hub._stop_hour is None
    await advance(hass, freezer, feed, NOW + timedelta(days=3))
    assert len(feed.calls) == 3
    assert (await call(hass))["days"]
    assert len(feed.calls) == 6


@pytest.mark.parametrize("month,day", [(3, 28), (10, 31)])
async def test_clock_change_has_no_current_hour_or_sensor_fetch(
    hass, freezer, feed, month, day
):
    when = datetime(2027, month, day, 9, tzinfo=MADRID)
    freezer.move_to(when)
    feed.owner.now = when
    await setup(hass, create_entry(hass, KEYS))
    await advance(hass, freezer, feed, when + timedelta(minutes=6))
    assert not feed.calls
    assert all(state(hass, key) == STATE_UNAVAILABLE for key in KEYS)
    assert when.date().isoformat() not in (await call(hass))["days"]
    assert len(feed.calls) == 3


async def test_missing_data_retry_once_then_action_supplies_negative_residual(
    hass, freezer, feed
):
    feed.days = 0
    await setup(hass, create_entry(hass, KEYS))
    assert all(state(hass, key) == STATE_UNAVAILABLE for key in KEYS)
    attempts = len(feed.calls)
    assert attempts
    await advance(hass, freezer, feed, NOW + timedelta(minutes=6))
    assert len(feed.calls) == attempts * 2
    await advance(hass, freezer, feed, NOW + timedelta(minutes=12))
    assert len(feed.calls) == attempts * 2
    feed.days = 2
    wind = payload(1777)
    wind["indicator"]["values"][NOW.hour]["value"] = 16000
    feed.replies[1777] = Reply(wind)
    assert (await call(hass))["days"]
    assert float(state(hass, KEYS[3])) == -900
    assert float(state(hass, KEYS[1])) == 16000


async def test_action_denial_clears_cached_sensor_data(hass, freezer, feed):
    feed.days = 1
    await setup(hass, create_entry(hass, KEYS))
    assert len(feed.calls) == 3
    await advance(hass, freezer, feed, NOW + timedelta(hours=1))
    assert len(feed.calls) == 3
    feed.replies[1775] = Reply({}, 401)
    assert not (await call(hass))["days"]
    assert len(feed.calls) == 4
    assert all(state(hass, key) == STATE_UNAVAILABLE for key in KEYS)
    await advance(hass, freezer, feed, NOW + timedelta(hours=2))
    assert len(feed.calls) == 4


async def test_private_access_removed_on_reload(hass, freezer, feed):
    entry = create_entry(hass, [KEYS[3]])
    await setup(hass, entry)
    eid = entity_id(hass, KEYS[3])
    assert float(hass.states.get(eid).state) == 10400
    hass.config_entries.async_update_entry(
        entry, options={ATTR_ENABLE_PRIVATE_API: False}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert not (await call(hass))["days"]
    assert (
        hass.states.get(eid) is None or hass.states.get(eid).state == STATE_UNAVAILABLE
    )
    assert services.forecast_hub(hass)._stop_hour is None
    assert len(feed.calls) == 3


async def test_concurrent_action_and_sensors(hass, feed):
    entry = create_entry(hass, KEYS)
    started = asyncio.Event()
    release = asyncio.Event()
    original = residual._fetch

    async def blocked(*args):
        started.set()
        await release.wait()
        return await original(*args)

    with patch.object(residual, "_fetch", blocked):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await asyncio.wait_for(started.wait(), 2)
        action = hass.async_create_task(call(hass))
        release.set()
        assert (await action)["days"]
        await hass.async_block_till_done()
    assert len(feed.calls) == 3
    assert float(state(hass, KEYS[3])) == 10400


async def test_unload_during_fetch_cancels_pending_sensor_work(hass, feed):
    entry = create_entry(hass, [KEYS[1]])
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def blocked(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    with patch.object(residual, "_fetch", blocked):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await asyncio.wait_for(started.wait(), 2)
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    assert stopped.is_set()
    hub = services.forecast_hub(hass)
    assert hub._stop_hour is hub._cancel_delay is None


async def test_switch_owner_during_request(hass, feed):
    first = create_entry(hass)
    create_entry(hass, [KEYS[0]], TARIFFS[1])
    started = asyncio.Event()
    release = asyncio.Event()
    original = residual._fetch

    async def blocked(*args):
        started.set()
        await release.wait()
        return await original(*args)

    with patch.object(residual, "_fetch", blocked):
        assert await hass.config_entries.async_setup(first.entry_id)
        await asyncio.wait_for(started.wait(), 2)
        assert await hass.config_entries.async_unload(first.entry_id)
        release.set()
        await hass.async_block_till_done()
    assert len(feed.calls) == 3
    assert float(state(hass, KEYS[0], TARIFFS[1])) == 26100


async def test_midnight_without_tomorrow_clears_old_value_before_refresh(
    hass, freezer, feed
):
    feed.days = 1
    await setup(hass, create_entry(hass, [KEYS[2]]))
    assert float(state(hass, KEYS[2])) == 11000
    midnight = NOW.replace(day=8, hour=0, minute=0, second=1)
    await advance(hass, freezer, feed, midnight)
    assert state(hass, KEYS[2]) == STATE_UNAVAILABLE
    assert len(feed.calls) == 3
    await advance(hass, freezer, feed, midnight + timedelta(seconds=32))
    assert float(state(hass, KEYS[2])) == 0
    assert len(feed.calls) == 6


async def test_last_sensor_removed_while_queued_behind_action(hass, feed):
    """An owner switch must not let abandoned sensor work start another fetch."""
    first = create_entry(hass)
    create_entry(hass, tariff=TARIFFS[1])
    await setup(hass, first)
    hub = services.forecast_hub(hass)
    started = asyncio.Event()
    release = asyncio.Event()
    original = residual._fetch

    async def blocked(*args):
        started.set()
        await release.wait()
        return await original(*args)

    with patch.object(residual, "_fetch", side_effect=blocked) as fetch:
        action = hass.async_create_task(call(hass))
        await asyncio.wait_for(started.wait(), 2)
        remove = hub.subscribe(first, lambda values: None)
        await asyncio.sleep(0)
        assert hub._task and not hub._task.done()
        remove()
        assert await hass.config_entries.async_unload(first.entry_id)
        release.set()
        assert not (await action)["days"]
        await hass.async_block_till_done()
        assert fetch.await_count == 1
        assert not feed.calls
    assert (await call(hass))["days"]
    assert len(feed.calls) == 3
