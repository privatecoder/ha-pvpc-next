"""Tests for period helper calls in PVPC sensors."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from custom_components.pvpc_next.aiopvpc.const import KEY_PVPC
from homeassistant.const import CONF_NAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pvpc_next.const import (
    ATTR_BETTER_PRICE_TARGET,
    ATTR_ENABLE_PRIVATE_API,
    ATTR_HOLIDAY_SOURCE,
    ATTR_NEXT_BEST_IN_UPDATE,
    ATTR_NEXT_PERIOD_IN_UPDATE,
    ATTR_NEXT_POWER_PERIOD_IN_UPDATE,
    ATTR_NEXT_PRICE_IN_UPDATE,
    ATTR_POWER_P1,
    ATTR_POWER_P3,
    ATTR_TARIFF,
    DEFAULT_BETTER_PRICE_TARGET,
    DEFAULT_TARIFF,
    DEFAULT_UPDATE_FREQUENCY,
    DOMAIN,
)
from custom_components.pvpc_next.coordinator import ElecPricesDataUpdateCoordinator
from custom_components.pvpc_next.sensor import (
    _format_time_to_next_period,
    _format_time_to_next_price,
    _format_time_to_next_power_period,
)


def _entry_data(holiday_source: str) -> dict:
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
        ATTR_HOLIDAY_SOURCE: holiday_source,
    }


def _coordinator(hass, holiday_source: str) -> ElecPricesDataUpdateCoordinator:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data=_entry_data(holiday_source),
    )
    with patch("custom_components.pvpc_next.coordinator.PVPCData"):
        coordinator = ElecPricesDataUpdateCoordinator(
            hass, entry, sensor_keys=set(), use_private_api=False
        )
    coordinator.api.tariff = DEFAULT_TARIFF
    coordinator.data = SimpleNamespace(
        sensors={KEY_PVPC: {datetime(2026, 2, 3, 0, tzinfo=timezone.utc): 0.1}}
    )
    return coordinator


async def test_next_period_uses_configured_holiday_source(hass) -> None:
    """Next period helper forwards configured holiday source."""
    coordinator = _coordinator(hass, "python-holidays")
    with (
        patch(
            "custom_components.pvpc_next.sensor.get_current_and_next_price_periods",
            return_value=("P1", "P2", timedelta(hours=1)),
        ) as mock_periods,
        patch(
            "custom_components.pvpc_next.sensor.dt_util.utcnow",
            return_value=datetime(2026, 2, 3, 10, 10, tzinfo=timezone.utc),
        ),
    ):
        _format_time_to_next_period(coordinator)

    assert mock_periods.call_args.kwargs["holiday_source"] == "python-holidays"


async def test_next_power_period_uses_configured_holiday_source(hass) -> None:
    """Next power period helper forwards configured holiday source."""
    coordinator = _coordinator(hass, "csv")
    with (
        patch(
            "custom_components.pvpc_next.sensor.get_current_and_next_power_periods",
            return_value=("P1", "P3", timedelta(hours=1)),
        ) as mock_periods,
        patch(
            "custom_components.pvpc_next.sensor.dt_util.utcnow",
            return_value=datetime(2026, 2, 3, 10, 10, tzinfo=timezone.utc),
        ),
    ):
        _format_time_to_next_power_period(coordinator)

    assert mock_periods.call_args.kwargs["holiday_source"] == "csv"


@pytest.mark.parametrize(
    "formatter", [_format_time_to_next_period, _format_time_to_next_power_period]
)
async def test_period_countdown_without_prices_has_no_native_value(hass, formatter):
    """Home Assistant derives availability separately from the native value."""
    coordinator = _coordinator(hass, "python-holidays")
    coordinator.data.sensors.clear()
    assert formatter(coordinator) is None


@pytest.mark.parametrize(
    "formatter", [_format_time_to_next_period, _format_time_to_next_power_period]
)
@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc), "29:30"),
        (datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc), "30:30"),
    ],
)
async def test_countdown_measures_elapsed_time_to_monday(
    hass, formatter, now, expected
):
    """The two Madrid DST Sundays have different elapsed hours until Monday at 08:00."""
    coordinator = _coordinator(hass, "python-holidays")
    await hass.config.async_set_time_zone("Europe/Madrid")
    with patch("custom_components.pvpc_next.sensor.dt_util.utcnow", return_value=now):
        assert formatter(coordinator) == expected


@pytest.mark.parametrize(("minute", "expected"), [(0, "01:00"), (59, "00:01")])
async def test_minute_countdown_tolerates_scheduled_callback_jitter(
    hass, minute, expected
):
    """A callback fractionally after a minute boundary still shows that minute."""
    coordinator = _coordinator(hass, "python-holidays")
    now = datetime(2026, 2, 2, 23, minute, 0, 100000, tzinfo=timezone.utc)
    with patch("custom_components.pvpc_next.sensor.dt_util.utcnow", return_value=now):
        assert _format_time_to_next_price(coordinator) == expected
