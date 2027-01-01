"""HA registry and config-entry checks for the D+1 data service."""

from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import SupportsResponse

from custom_components.pvpc_next import async_setup
from custom_components.pvpc_next.const import (
    ATTR_ENABLE_PRIVATE_API,
    DEFAULT_TARIFF,
    DOMAIN,
    LEGACY_ATTR_ENABLE_INJECTION_PRICE,
)
from custom_components.pvpc_next import services


def entry(key, tariff=DEFAULT_TARIFF):
    """Provide a synthetic, active, configured entry."""
    return SimpleNamespace(
        entry_id=key,
        state=ConfigEntryState.LOADED,
        disabled_by=None,
        runtime_data=SimpleNamespace(
            api=SimpleNamespace(using_private_api=True, tariff=tariff)
        ),
        data={CONF_API_TOKEN: "synthetic-" + key, ATTR_ENABLE_PRIVATE_API: True},
        options={},
    )


def choose(*entries):
    config = SimpleNamespace(
        async_entries=lambda domain: entries if domain == DOMAIN else []
    )
    return services._access(SimpleNamespace(config_entries=config))


def test_defined_stable_selection_prefers_regular_tariff():
    regular = entry("z")
    other = entry("a", "other")
    earlier = entry("b")
    assert choose(regular, other) == choose(other, regular)
    assert choose(regular, other)[1] == "synthetic-z"
    assert choose(regular, earlier)[1] == "synthetic-b"
    regular.state = ConfigEntryState.NOT_LOADED
    assert choose(regular, other)[1] == "synthetic-a"


def test_recheck_runtime_and_option_consent():
    sample = entry("example")
    sample.runtime_data.api.using_private_api = False
    assert choose(sample) is None
    sample.runtime_data.api.using_private_api = True
    sample.options[ATTR_ENABLE_PRIVATE_API] = False
    assert choose(sample) is None
    sample.options.clear()
    sample.disabled_by = "user"
    assert choose(sample) is None
    sample.disabled_by = None
    sample.data.pop(ATTR_ENABLE_PRIVATE_API)
    sample.options[LEGACY_ATTR_ENABLE_INJECTION_PRICE] = False
    assert choose(sample) is None
    sample.options[LEGACY_ATTR_ENABLE_INJECTION_PRICE] = True
    assert choose(sample) is not None
    sample.options[CONF_API_TOKEN] = None
    assert choose(sample) is None


def test_bad_token_never_creates_requests():
    sample = entry("example")
    for value in (None, 42, False, "", " ", "invalid\nheader"):
        sample.options[CONF_API_TOKEN] = value
        assert choose(sample) is None


async def test_register_once_and_only_return_public_data(hass):
    with patch.object(services, "async_get_clientsession") as session:
        assert await async_setup(hass, {})
        assert await async_setup(hass, {})
        action = "get_residual_forecast"
        assert hass.services.has_service(DOMAIN, action)
        assert hass.services.supports_response(DOMAIN, action) is SupportsResponse.ONLY
        result = await hass.services.async_call(
            DOMAIN, action, {}, blocking=True, return_response=True
        )
        assert result == {
            "schema": 1,
            "days": {},
            "unit": "MW",
            "timezone": "Europe/Madrid",
        }
        session.assert_not_called()
