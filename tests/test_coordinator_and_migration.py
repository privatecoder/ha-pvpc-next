"""Tests for PVPC client creation and entry migration."""

from datetime import datetime, timezone
import logging
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from custom_components.pvpc_next.aiopvpc.const import (
    EsiosApiData,
    KEY_ADJUSTMENT,
    KEY_INDEXED,
    KEY_INJECTION,
    KEY_PVPC,
)
from homeassistant.const import CONF_API_TOKEN, CONF_NAME
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pvpc_next import (
    _apply_update_frequency_disables,
    async_migrate_entry,
    async_setup_entry,
)
from custom_components.pvpc_next.const import (
    ATTR_BETTER_PRICE_TARGET,
    ATTR_ENABLE_PRIVATE_API,
    ATTR_HOLIDAY_SOURCE,
    ATTR_NEXT_BEST_IN_UPDATE,
    ATTR_NEXT_PERIOD_IN_UPDATE,
    ATTR_NEXT_POWER_PERIOD_IN_UPDATE,
    ATTR_NEXT_PRICE_IN_UPDATE,
    ATTR_PRICE_MODE,
    ATTR_SHOW_REFERENCE_PRICE,
    ATTR_POWER_P1,
    ATTR_POWER_P3,
    ATTR_TARIFF,
    DEFAULT_BETTER_PRICE_TARGET,
    DEFAULT_HOLIDAY_SOURCE,
    DEFAULT_PRICE_MODE,
    DEFAULT_TARIFF,
    DEFAULT_UPDATE_FREQUENCY,
    DOMAIN,
)
from custom_components.pvpc_next.coordinator import ElecPricesDataUpdateCoordinator
from custom_components.pvpc_next.helpers import get_enabled_sensor_keys


def _entry_data() -> dict:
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
        ATTR_ENABLE_PRIVATE_API: False,
        ATTR_PRICE_MODE: DEFAULT_PRICE_MODE,
        ATTR_SHOW_REFERENCE_PRICE: False,
    }


async def test_coordinator_passes_holiday_source_to_pvpc_client(hass):
    """Coordinator passes configured holiday source to PVPCData."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data={**_entry_data(), ATTR_HOLIDAY_SOURCE: "csv"},
    )

    with patch("custom_components.pvpc_next.coordinator.PVPCData") as mock_pvpc_data:
        ElecPricesDataUpdateCoordinator(
            hass, entry, sensor_keys=set(), use_private_api=False
        )

    assert mock_pvpc_data.call_args.kwargs["holiday_source"] == "csv"


@pytest.mark.parametrize("token", ["", " ", "bad\nheader", "ñ", 42])
async def test_private_setup_rejects_malformed_credentials_before_io(hass, token):
    """Legacy values must not enter the transport or silently select public mode."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=7,
        unique_id=DEFAULT_TARIFF,
        data={**_entry_data(), ATTR_ENABLE_PRIVATE_API: True, CONF_API_TOKEN: token},
    )
    entry.add_to_hass(hass)
    with (
        patch.object(
            ElecPricesDataUpdateCoordinator, "async_config_entry_first_refresh"
        ) as refresh,
        patch.object(hass.config_entries, "async_forward_entry_setups"),
        patch("custom_components.pvpc_next._sync_dependency_log_levels"),
        pytest.raises(ConfigEntryAuthFailed),
    ):
        await async_setup_entry(hass, entry)
    refresh.assert_not_awaited()


async def test_coordinator_uses_current_holiday_default(hass):
    """Coordinator uses csv if holiday source is not configured."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data=_entry_data(),
    )

    with patch("custom_components.pvpc_next.coordinator.PVPCData") as mock_pvpc_data:
        ElecPricesDataUpdateCoordinator(
            hass, entry, sensor_keys=set(), use_private_api=False
        )

    assert mock_pvpc_data.call_args.kwargs["holiday_source"] == DEFAULT_HOLIDAY_SOURCE


async def test_migration_sets_holiday_source_for_existing_entries(hass):
    """Migration upgrades to v7 and sets default holiday source."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        version=6,
        unique_id=DEFAULT_TARIFF,
        data=_entry_data(),
    )
    entry.add_to_hass(hass)

    assert await async_migrate_entry(hass, entry)
    assert entry.version == 7
    assert entry.data[ATTR_HOLIDAY_SOURCE] == DEFAULT_HOLIDAY_SOURCE
    assert entry.unique_id == DEFAULT_TARIFF


@pytest.mark.parametrize("version", [6, 8])
async def test_migration_with_current_data(hass, version):
    """Keep mappings intact on version-only upgrades and reject downgrades."""
    data = {**_entry_data(), ATTR_HOLIDAY_SOURCE: DEFAULT_HOLIDAY_SOURCE}
    options = {ATTR_POWER_P3: 4.1}
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=version,
        unique_id=DEFAULT_TARIFF,
        data=data,
        options=options,
    )
    entry.add_to_hass(hass)
    assert await async_migrate_entry(hass, entry) is (version < 7)
    assert entry.version == max(version, 7)
    assert entry.unique_id == DEFAULT_TARIFF
    assert entry.data == data
    assert entry.options == options


async def test_user_disabled_countdown_stays_disabled(hass):
    """Options must not claim ownership of a user's disable flag."""
    entry = MockConfigEntry(domain=DOMAIN, version=7, data=_entry_data())
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    countdown = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DEFAULT_TARIFF}_pvpc_next_price_in",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    for frequency in ("disabled", "minute"):
        _apply_update_frequency_disables(
            registry, entry, {ATTR_NEXT_PRICE_IN_UPDATE: frequency}
        )
        assert (
            registry.async_get(countdown.entity_id).disabled_by
            == er.RegistryEntryDisabler.USER
        )


@pytest.mark.parametrize("collision", ["entry", "entity", None])
async def test_migration_preflights_all_unique_ids(hass, collision):
    """Resolve legacy aliases only if every target is free."""
    data = {**_entry_data(), ATTR_TARIFF: "2.0TD"}
    entry = MockConfigEntry(domain=DOMAIN, version=6, data=data, unique_id="2.0TD")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    original = registry.async_get_or_create(
        "sensor", DOMAIN, "2.0TD", config_entry=entry
    )
    registry.async_get_or_create(
        "sensor", DOMAIN, "2.0TD_INYECTION", config_entry=entry
    )
    if collision == "entry":
        MockConfigEntry(domain=DOMAIN, unique_id=DEFAULT_TARIFF).add_to_hass(hass)
    elif collision == "entity":
        registry.async_get_or_create("sensor", DOMAIN, f"{DEFAULT_TARIFF}_INJECTION")
    assert await async_migrate_entry(hass, entry) is (collision is None)
    assert entry.version == (6 if collision else 7)
    assert entry.unique_id == ("2.0TD" if collision else DEFAULT_TARIFF)
    assert registry.async_get(original.entity_id).unique_id == entry.unique_id


def test_private_polling_respects_disabled_entities_and_derived_prices():
    """PVPC attributes still need prices when Current Price and Injection are off."""
    entries = [
        SimpleNamespace(unique_id=DEFAULT_TARIFF, disabled=True),
        SimpleNamespace(unique_id=f"{DEFAULT_TARIFF}_INJECTION", disabled=True),
        SimpleNamespace(unique_id=f"{DEFAULT_TARIFF}_pvpc_next_price", disabled=False),
    ]
    assert get_enabled_sensor_keys(True, entries, True) == {KEY_PVPC}


@pytest.mark.parametrize(
    ("mode", "show", "disabled", "expected"),
    [
        ("pvpc", True, {"INDEXED"}, {KEY_PVPC, KEY_INJECTION}),
        ("indexed", False, set(), {KEY_PVPC, KEY_ADJUSTMENT, KEY_INJECTION}),
        ("indexed", True, {KEY_PVPC}, {KEY_PVPC, KEY_INJECTION}),
        ("indexed", False, {KEY_PVPC}, {KEY_INJECTION}),
    ],
)
def test_private_polling_only_fetches_enabled_prices(mode, show, disabled, expected):
    """Request both indexed inputs only if an enabled entity consumes them."""
    entries = [
        SimpleNamespace(
            unique_id=DEFAULT_TARIFF if key == KEY_PVPC else f"{DEFAULT_TARIFF}_{key}",
            disabled=key in disabled,
        )
        for key in (
            KEY_PVPC,
            KEY_INJECTION,
            "INDEXED",
            "PVPC_REFERENCE",
            "pvpc_data_id",
        )
    ]
    assert (
        get_enabled_sensor_keys(
            True, entries, True, price_mode=mode, show_reference_price=show
        )
        == expected
    )


async def test_hidden_reference_no_longer_polled(hass, caplog):
    """A retained registry entry cannot override the reference option."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=7,
        unique_id=DEFAULT_TARIFF,
        data={
            **_entry_data(),
            ATTR_ENABLE_PRIVATE_API: True,
            CONF_API_TOKEN: "synthetic",
        },
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for suffix in ("", "_INDEXED", "_INJECTION"):
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{DEFAULT_TARIFF}{suffix}",
            config_entry=entry,
            disabled_by=er.RegistryEntryDisabler.USER
            if suffix == "_INJECTION"
            else None,
        )
    with (
        caplog.at_level(logging.DEBUG, logger="custom_components.pvpc_next"),
        patch.object(
            ElecPricesDataUpdateCoordinator, "async_config_entry_first_refresh"
        ),
        patch.object(hass.config_entries, "async_forward_entry_setups"),
        patch("custom_components.pvpc_next.coordinator.PVPCData") as client,
        patch("custom_components.pvpc_next._sync_dependency_log_levels"),
    ):
        await async_setup_entry(hass, entry)
    assert set(client.call_args.kwargs["sensor_keys"]) == {KEY_PVPC}
    assert entry.entry_id not in caplog.text
    assert entry.data[CONF_NAME] not in caplog.text


async def test_indexed_entry_setup_and_unload_share_one_refresh(hass):
    """Load real entities with synthetic prices and release shared subscriptions."""
    data = {
        **_entry_data(),
        ATTR_ENABLE_PRIVATE_API: True,
        ATTR_PRICE_MODE: "indexed",
        ATTR_SHOW_REFERENCE_PRICE: True,
        ATTR_HOLIDAY_SOURCE: "python-holidays",
        CONF_API_TOKEN: "synthetic",
    }
    entry = MockConfigEntry(
        domain=DOMAIN, version=7, data=data, unique_id=DEFAULT_TARIFF
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    async def update(api, _previous, now):
        hour = now.replace(minute=0, second=0, microsecond=0)
        values = {
            KEY_PVPC: 0.15,
            KEY_ADJUSTMENT: 0.04,
            KEY_INDEXED: 0.11,
            KEY_INJECTION: 0.05,
        }
        result = EsiosApiData(
            last_update=now,
            data_source="esios",
            sensors={key: {hour: price} for key, price in values.items()},
            availability={},
        )
        for key in values:
            api.process_state_and_attributes(result, key, now)
        return result

    with (
        patch(
            "custom_components.pvpc_next.coordinator.PVPCData.async_update_all",
            autospec=True,
            side_effect=update,
        ) as refresh,
        patch("custom_components.pvpc_next._sync_dependency_log_levels"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        try:
            await hass.async_block_till_done()
            refresh.assert_awaited_once()
            for suffix, value in (
                ("", "0.11"),
                ("_PVPC_REFERENCE", "0.15"),
                ("_pvpc_min_price", "0.15"),
            ):
                entity_id = registry.async_get_entity_id(
                    "sensor", DOMAIN, f"{DEFAULT_TARIFF}{suffix}"
                )
                assert hass.states.get(entity_id).state == value
        finally:
            assert await hass.config_entries.async_unload(entry.entry_id)


async def test_log_api_fetch_includes_source_and_series_details(hass, caplog):
    """Debug logs include fetched source and per-series payload details."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data={**_entry_data(), ATTR_HOLIDAY_SOURCE: "csv"},
    )
    coordinator = ElecPricesDataUpdateCoordinator(
        hass, entry, sensor_keys=set(), use_private_api=False
    )
    coordinator.api.sensor_attributes["PVPC"] = {"data_id": "1001"}
    api_data = EsiosApiData(
        last_update=datetime(2026, 1, 2, tzinfo=timezone.utc),
        data_source="esios_public",
        sensors={
            "PVPC": {
                datetime(2026, 1, 2, 0, tzinfo=timezone.utc): 0.12345,
                datetime(2026, 1, 2, 1, tzinfo=timezone.utc): 0.23456,
            }
        },
        availability={"PVPC": True},
    )

    with caplog.at_level(
        logging.DEBUG, logger="custom_components.pvpc_next.coordinator"
    ):
        # pylint: disable=protected-access
        coordinator._log_api_fetch(
            api_data, datetime(2026, 1, 2, 2, tzinfo=timezone.utc)
        )

    assert "source=esios_public" in caplog.text
    assert "fetched_keys=['PVPC']" in caplog.text
    assert "series=PVPC data_id=1001 points=2" in caplog.text
