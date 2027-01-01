"""Tests for PVPC Next config and options flows."""

import json
from pathlib import Path
from unittest.mock import patch

import aiohttp
import pytest
import voluptuous as vol
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER
from homeassistant.const import CONF_API_TOKEN, CONF_NAME
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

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


@pytest.fixture(autouse=True)
def isolate_setup():
    """Keep config flow tests independent of price downloads."""
    with patch("custom_components.pvpc_next.async_setup_entry", return_value=True):
        yield


async def test_user_flow_persists_holiday_source(hass):
    """User flow stores selected holiday source in config entry data."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "PVPC Test",
            ATTR_TARIFF: DEFAULT_TARIFF,
            ATTR_POWER_P1: 4.4,
            ATTR_POWER_P3: 3.3,
            ATTR_BETTER_PRICE_TARGET: DEFAULT_BETTER_PRICE_TARGET,
            ATTR_NEXT_PRICE_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_BEST_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_POWER_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_HOLIDAY_SOURCE: "csv",
            ATTR_ENABLE_PRIVATE_API: False,
        },
    )

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][ATTR_HOLIDAY_SOURCE] == "csv"
    assert result["data"][ATTR_PRICE_MODE] == DEFAULT_PRICE_MODE


async def test_options_flow_persists_holiday_source(hass):
    """Options flow stores selected holiday source in options data."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data={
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
            ATTR_ENABLE_PRIVATE_API: False,
            ATTR_PRICE_MODE: DEFAULT_PRICE_MODE,
            ATTR_SHOW_REFERENCE_PRICE: False,
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            ATTR_POWER_P1: 5.0,
            ATTR_POWER_P3: 4.0,
            ATTR_BETTER_PRICE_TARGET: DEFAULT_BETTER_PRICE_TARGET,
            ATTR_NEXT_PRICE_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_BEST_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_POWER_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_HOLIDAY_SOURCE: "csv",
            ATTR_ENABLE_PRIVATE_API: False,
        },
    )

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][ATTR_HOLIDAY_SOURCE] == "csv"
    assert result["data"][ATTR_PRICE_MODE] == DEFAULT_PRICE_MODE


async def test_options_flow_private_api_exposes_mode_step(hass):
    """Options flow should ask for mode when private API is enabled with token."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PVPC Test",
        unique_id=DEFAULT_TARIFF,
        data={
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
            ATTR_PRICE_MODE: DEFAULT_PRICE_MODE,
            ATTR_SHOW_REFERENCE_PRICE: False,
            CONF_API_TOKEN: "token",
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            ATTR_POWER_P1: 5.0,
            ATTR_POWER_P3: 4.0,
            ATTR_BETTER_PRICE_TARGET: DEFAULT_BETTER_PRICE_TARGET,
            ATTR_NEXT_PRICE_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_BEST_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_POWER_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_HOLIDAY_SOURCE: "csv",
            ATTR_ENABLE_PRIVATE_API: True,
        },
    )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "price_mode"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={ATTR_PRICE_MODE: "indexed", ATTR_SHOW_REFERENCE_PRICE: True},
    )

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][ATTR_PRICE_MODE] == "indexed"
    assert result["data"][ATTR_SHOW_REFERENCE_PRICE] is True


async def test_user_flow_private_api_token_enables_indexed_mode_step(hass):
    """Private API setup should expose mode selection after valid token."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "PVPC Test",
            ATTR_TARIFF: DEFAULT_TARIFF,
            ATTR_POWER_P1: 4.4,
            ATTR_POWER_P3: 3.3,
            ATTR_BETTER_PRICE_TARGET: DEFAULT_BETTER_PRICE_TARGET,
            ATTR_NEXT_PRICE_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_BEST_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_POWER_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_HOLIDAY_SOURCE: "csv",
            ATTR_ENABLE_PRIVATE_API: True,
        },
    )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "api_token"

    with patch(
        "custom_components.pvpc_next.config_flow.PVPCData.check_api_token",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_API_TOKEN: "token"},
        )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "price_mode"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={ATTR_PRICE_MODE: "indexed", ATTR_SHOW_REFERENCE_PRICE: True},
    )

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][ATTR_ENABLE_PRIVATE_API] is True
    assert result["data"][ATTR_PRICE_MODE] == "indexed"
    assert result["data"][ATTR_SHOW_REFERENCE_PRICE] is True


@pytest.mark.parametrize("raised_exc", [aiohttp.ClientError, TimeoutError])
async def test_user_flow_api_token_transient_error_shows_cannot_connect(
    hass, raised_exc
):
    """Transient API failures re-show the token form with cannot_connect."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] == FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "PVPC Test",
            ATTR_TARIFF: DEFAULT_TARIFF,
            ATTR_POWER_P1: 4.4,
            ATTR_POWER_P3: 3.3,
            ATTR_BETTER_PRICE_TARGET: DEFAULT_BETTER_PRICE_TARGET,
            ATTR_NEXT_PRICE_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_BEST_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_NEXT_POWER_PERIOD_IN_UPDATE: DEFAULT_UPDATE_FREQUENCY,
            ATTR_HOLIDAY_SOURCE: "csv",
            ATTR_ENABLE_PRIVATE_API: True,
        },
    )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "api_token"

    with patch(
        "custom_components.pvpc_next.config_flow.PVPCData.check_api_token",
        side_effect=raised_exc,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_API_TOKEN: "token"},
        )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "api_token"
    assert result["errors"] == {"base": "cannot_connect"}
    assert CONF_API_TOKEN in result["data_schema"].schema
    assert result["description_placeholders"]["mail_to_link"]

    # the flow recovers once the API is reachable again
    with patch(
        "custom_components.pvpc_next.config_flow.PVPCData.check_api_token",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_API_TOKEN: "token"},
        )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "price_mode"


@pytest.mark.parametrize("with_override", [False, True])
async def test_reauth_updates_effective_token_only(hass, with_override):
    """Updating credentials preserves all other data and options."""
    data = {
        CONF_NAME: "PVPC Test",
        ATTR_TARIFF: DEFAULT_TARIFF,
        ATTR_NEXT_PERIOD_IN_UPDATE: "hourly",
        ATTR_ENABLE_PRIVATE_API: True,
        CONF_API_TOKEN: "synthetic-old",
    }
    options = {ATTR_PRICE_MODE: "indexed"}
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=7,
        unique_id=DEFAULT_TARIFF,
        data=data,
        options={**options, CONF_API_TOKEN: "synthetic-override"}
        if with_override
        else options,
    )
    entry.add_to_hass(hass)
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN, context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=data
    )
    assert result["step_id"] == "reauth_confirm"
    assert next(iter(result["data_schema"].schema)).default is vol.UNDEFINED
    with (
        patch(
            "custom_components.pvpc_next.config_flow.PVPCData.check_api_token",
            return_value=True,
        ),
        patch.object(hass.config_entries, "async_schedule_reload") as schedule_reload,
    ):
        result = await flow.async_configure(
            result["flow_id"], {CONF_API_TOKEN: "synthetic-new"}
        )
    assert result["reason"] == "reauth_successful"
    schedule_reload.assert_called_once_with(entry.entry_id)
    assert entry.data == {**data, CONF_API_TOKEN: "synthetic-new"}
    assert entry.options == options


async def test_options_validate_new_token_before_allowing_indexed_mode(hass):
    """A newly supplied token must be verified before exposing private modes."""
    entry = MockConfigEntry(
        domain=DOMAIN, version=7, data={ATTR_TARIFF: DEFAULT_TARIFF}
    )
    entry.add_to_hass(hass)
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    result = await flow.async_configure(
        result["flow_id"], {ATTR_ENABLE_PRIVATE_API: True}
    )
    with patch(
        "custom_components.pvpc_next.config_flow.PVPCData.check_api_token",
        return_value=True,
    ) as check:
        result = await flow.async_configure(
            result["flow_id"], {CONF_API_TOKEN: "synthetic"}
        )
    check.assert_awaited_once()
    assert result["step_id"] == "price_mode"


@pytest.mark.parametrize("options", [False, True])
@pytest.mark.parametrize(
    ("value", "error"),
    [
        ("", "invalid_auth"),
        ("   ", "invalid_auth"),
        ("é", "invalid_auth"),
        ("invalid\nheader", "invalid_auth"),
        (" padded ", "invalid_auth"),
        ("synthetic", "invalid_auth"),
        ("synthetic", "cannot_connect"),
    ],
)
async def test_token_form_rejects_bad_credentials_and_keeps_fields(
    hass, options, value, error
):
    """Setup and options should never accept empty or rejected credentials."""
    if options:
        entry = MockConfigEntry(
            domain=DOMAIN, version=7, data={ATTR_TARIFF: DEFAULT_TARIFF}
        )
        entry.add_to_hass(hass)
        flow = hass.config_entries.options
        result = await flow.async_init(entry.entry_id)
    else:
        flow = hass.config_entries.flow
        result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(
        result["flow_id"], {ATTR_ENABLE_PRIVATE_API: True}
    )
    assert result["step_id"] == "api_token"
    with patch(
        "custom_components.pvpc_next.config_flow.PVPCData.check_api_token",
        return_value=False,
        side_effect=TimeoutError if error == "cannot_connect" else None,
    ) as check:
        result = await flow.async_configure(result["flow_id"], {CONF_API_TOKEN: value})
    assert result["errors"] == {"base": error}
    assert result["step_id"] == "api_token"
    assert CONF_API_TOKEN in result["data_schema"].schema
    assert result["description_placeholders"]["mail_to_link"]
    assert check.await_count == int(value == "synthetic")


async def test_options_can_replace_token_without_echoing_it(hass):
    """Keep normal options edits quick while supporting explicit credential rotation."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=7,
        data={
            ATTR_TARIFF: DEFAULT_TARIFF,
            ATTR_ENABLE_PRIVATE_API: True,
            CONF_API_TOKEN: "synthetic-old",
        },
    )
    entry.add_to_hass(hass)
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    result = await flow.async_configure(result["flow_id"], {"replace_api_token": True})
    assert result["step_id"] == "api_token"
    assert next(iter(result["data_schema"].schema)).default is vol.UNDEFINED
    with patch(
        "custom_components.pvpc_next.config_flow.PVPCData.check_api_token",
        return_value=True,
    ) as check:
        result = await flow.async_configure(
            result["flow_id"], {CONF_API_TOKEN: "synthetic-new"}
        )
    check.assert_awaited_once()
    result = await flow.async_configure(result["flow_id"], {ATTR_PRICE_MODE: "indexed"})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert {**entry.data, **entry.options}[CONF_API_TOKEN] == "synthetic-new"


@pytest.mark.parametrize("language", ["en", "es", "de", "ca"])
def test_translation_files_cover_all_forms_and_errors(language):
    """Home Assistant looks for language JSON files even for English."""
    root = Path(__file__).parents[1] / "custom_components" / DOMAIN
    translations = json.loads((root / "translations" / f"{language}.json").read_text())
    if language == "en":
        assert translations == json.loads((root / "strings.json").read_text())
    assert translations["config"]["step"]["reauth_confirm"]["description"]
    for flow, step in (("config", "user"), ("options", "init")):
        assert {
            "invalid_auth",
            "cannot_connect",
            "indexed_requires_private_api",
        } <= set(translations[flow]["error"])
        power_label = translations[flow]["step"][step]["data"]["power_p3"]
        assert "(llano)" not in power_label and "(pla)" not in power_label
