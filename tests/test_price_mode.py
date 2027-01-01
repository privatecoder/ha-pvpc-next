"""Tests for price mode behavior."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from custom_components.pvpc_next.aiopvpc.const import (
    KEY_INDEXED,
    KEY_INJECTION,
    KEY_PVPC,
)
from homeassistant.const import CONF_API_TOKEN, CONF_NAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pvpc_next.const import (
    ATTR_BETTER_PRICE_TARGET,
    ATTR_ENABLE_PRIVATE_API,
    ATTR_HOLIDAY_SOURCE,
    ATTR_NEXT_BEST_IN_UPDATE,
    ATTR_NEXT_PERIOD_IN_UPDATE,
    ATTR_NEXT_POWER_PERIOD_IN_UPDATE,
    ATTR_NEXT_PRICE_IN_UPDATE,
    ATTR_SHOW_REFERENCE_PRICE,
    ATTR_POWER_P1,
    ATTR_POWER_P3,
    ATTR_PRICE_MODE,
    ATTR_TARIFF,
    DEFAULT_BETTER_PRICE_TARGET,
    DEFAULT_HOLIDAY_SOURCE,
    DEFAULT_TARIFF,
    DEFAULT_UPDATE_FREQUENCY,
    DOMAIN,
)
from custom_components.pvpc_next.coordinator import ElecPricesDataUpdateCoordinator
from custom_components.pvpc_next.sensor import (
    ATTRIBUTE_SENSOR_TYPES,
    SENSOR_TYPES,
    ElecPriceSensor,
    PVPCAttributeSensor,
    async_setup_entry,
)


def _entry_data(price_mode: str = "pvpc", show_reference_price: bool = False) -> dict:
    return {
        CONF_NAME: "PVPC Test",
        ATTR_TARIFF: DEFAULT_TARIFF,
        ATTR_POWER_P1: 4.4,
        ATTR_POWER_P3: 3.3,
        ATTR_BETTER_PRICE_TARGET: DEFAULT_BETTER_PRICE_TARGET,
        ATTR_NEXT_PRICE_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
        ATTR_NEXT_BEST_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
        ATTR_NEXT_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
        ATTR_NEXT_POWER_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
        ATTR_HOLIDAY_SOURCE: DEFAULT_HOLIDAY_SOURCE,
        ATTR_ENABLE_PRIVATE_API: True,
        ATTR_PRICE_MODE: price_mode,
        ATTR_SHOW_REFERENCE_PRICE: show_reference_price,
        CONF_API_TOKEN: "token",
    }


async def test_current_price_uses_indexed_series_when_mode_is_indexed(hass):
    """Current Price should read indexed state/attributes in indexed mode."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data=_entry_data(price_mode="indexed"),
    )
    with patch("custom_components.pvpc_next.coordinator.PVPCData"):
        coordinator = ElecPricesDataUpdateCoordinator(
            hass, entry, sensor_keys=set(), use_private_api=True
        )

    coordinator.data = SimpleNamespace(availability={KEY_INDEXED: True, KEY_PVPC: True})
    coordinator.api.states = {KEY_INDEXED: 0.12345}
    coordinator.api.sensor_attributes = {KEY_INDEXED: {"price_position": 1}}

    sensor = ElecPriceSensor(coordinator, SENSOR_TYPES[0], DEFAULT_TARIFF)

    assert sensor.available is True
    assert sensor.native_value == 0.12345
    assert sensor.extra_state_attributes["mode"] == "indexed"
    assert sensor.extra_state_attributes["price_position"] == 1


async def test_refresh_failure_hides_stale_readings(hass):
    """A failed refresh takes both prices and derived entities offline."""
    entry = MockConfigEntry(domain=DOMAIN, version=7, data=_entry_data())
    coordinator = ElecPricesDataUpdateCoordinator(hass, entry, {KEY_PVPC}, False)
    coordinator.data = SimpleNamespace(availability={KEY_PVPC: True})
    price = ElecPriceSensor(coordinator, SENSOR_TYPES[0], DEFAULT_TARIFF)
    desc = next(item for item in ATTRIBUTE_SENSOR_TYPES if item.key == "pvpc_min_price")
    minimum = PVPCAttributeSensor(coordinator, desc, DEFAULT_TARIFF)
    assert price.available and minimum.available
    coordinator.last_update_success = False
    assert not price.available
    assert not minimum.available


async def test_pvpc_id_is_independent_of_price_payload(hass):
    """The diagnostic indicator ID is fixed even if the series is missing."""
    entry = MockConfigEntry(domain=DOMAIN, version=7, data=_entry_data())
    coordinator = ElecPricesDataUpdateCoordinator(hass, entry, {KEY_PVPC}, True)
    coordinator.data = SimpleNamespace(availability={KEY_PVPC: False})
    desc = next(item for item in ATTRIBUTE_SENSOR_TYPES if item.key == "pvpc_data_id")
    sensor = PVPCAttributeSensor(coordinator, desc, DEFAULT_TARIFF)
    assert sensor.available
    assert sensor.native_value == "1001"


@pytest.mark.parametrize("price_key", [KEY_PVPC, KEY_INJECTION])
async def test_diagnostics_keep_a_series_after_last_price_is_removed(hass, price_key):
    """An entry with only diagnostic listeners still needs a valid poll."""
    entry = MockConfigEntry(domain=DOMAIN, version=7, data=_entry_data())
    coordinator = ElecPricesDataUpdateCoordinator(
        hass, entry, {price_key}, price_key == KEY_INJECTION
    )
    desc = next(item for item in ATTRIBUTE_SENSOR_TYPES if item.key == "pvpc_data_id")
    diagnostic = PVPCAttributeSensor(coordinator, desc, DEFAULT_TARIFF)
    diagnostic.hass = hass
    unsubscribe = coordinator.subscribe_series(price_key)
    await diagnostic.async_added_to_hass()
    try:
        assert coordinator.api._sensor_keys == {price_key}
        unsubscribe()
        assert coordinator.api._sensor_keys == {KEY_PVPC}
    finally:
        diagnostic._call_on_remove_callbacks()
    assert not coordinator.api._sensor_keys


async def test_canary_repeated_hour_attributes_are_exposed(hass):
    """The Canary Islands repeat 01:00 when clocks move back."""
    entry = MockConfigEntry(domain=DOMAIN, version=7, data=_entry_data())
    coordinator = ElecPricesDataUpdateCoordinator(hass, entry, {KEY_PVPC}, False)
    sensor = ElecPriceSensor(coordinator, SENSOR_TYPES[0], DEFAULT_TARIFF)
    attributes = {
        "price_01h": 0.11,
        "price_01h_d": 0.12,
        "price_next_day_01h": 0.13,
        "price_next_day_01h_d": 0.14,
    }
    coordinator.api.sensor_attributes[KEY_PVPC] = attributes
    assert sensor.extra_state_attributes == {**attributes, "mode": "pvpc"}


def test_daily_extremes_refresh_at_hour_boundaries():
    """The midnight callback must refresh both extrema without waiting for a poll."""
    descriptions = {desc.key: desc for desc in ATTRIBUTE_SENSOR_TYPES}
    for key in ("pvpc_min_price", "pvpc_max_price"):
        assert descriptions[key].update_on_hour


def test_price_levels_expose_all_enum_options():
    """Automations can enumerate every price category."""
    for desc in ATTRIBUTE_SENSOR_TYPES:
        if desc.translation_key == "price_level":
            assert desc.options == [
                "very_cheap",
                "cheap",
                "neutral",
                "expensive",
                "very_expensive",
            ]


async def test_price_mode_diagnostic_sensor_reports_effective_mode(hass):
    """Price mode diagnostic sensor should expose effective mode label."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data=_entry_data(price_mode="indexed"),
    )
    with patch("custom_components.pvpc_next.coordinator.PVPCData"):
        coordinator = ElecPricesDataUpdateCoordinator(
            hass, entry, sensor_keys=set(), use_private_api=True
        )

    coordinator.data = SimpleNamespace(availability={KEY_PVPC: True})
    desc = next(
        item for item in ATTRIBUTE_SENSOR_TYPES if item.key == "pvpc_price_mode"
    )
    sensor = PVPCAttributeSensor(coordinator, desc, DEFAULT_TARIFF)

    assert sensor.native_value == "indexed"


async def test_reference_sensor_current_indexed_in_pvpc_mode(hass):
    """PVPC mode exposes Current Indexed Price when show_reference_price is enabled."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data=_entry_data(price_mode="pvpc", show_reference_price=True),
    )
    with patch("custom_components.pvpc_next.coordinator.PVPCData"):
        coordinator = ElecPricesDataUpdateCoordinator(
            hass, entry, sensor_keys=set(), use_private_api=True
        )
    coordinator.api.using_private_api = True
    entry.runtime_data = coordinator
    added_entities = []
    await async_setup_entry(hass, entry, added_entities.extend)

    names = [
        entity.entity_description.name
        for entity in added_entities
        if isinstance(entity, ElecPriceSensor)
    ]
    assert "Current Indexed Price" in names
    assert "Current PVPC" not in names


async def test_reference_sensor_current_pvpc_in_indexed_mode(hass):
    """Indexed mode exposes Current PVPC when show_reference_price is enabled."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data=_entry_data(price_mode="indexed", show_reference_price=True),
    )
    with patch("custom_components.pvpc_next.coordinator.PVPCData"):
        coordinator = ElecPricesDataUpdateCoordinator(
            hass, entry, sensor_keys=set(), use_private_api=True
        )
    coordinator.api.using_private_api = True
    entry.runtime_data = coordinator
    added_entities = []
    await async_setup_entry(hass, entry, added_entities.extend)

    names = [
        entity.entity_description.name
        for entity in added_entities
        if isinstance(entity, ElecPriceSensor)
    ]
    assert "Current PVPC" in names
    assert "Current Indexed Price" not in names
