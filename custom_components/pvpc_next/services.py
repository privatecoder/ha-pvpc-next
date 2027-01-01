"""Public D+1 response action, independent of price updates."""

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.singleton import singleton

from .const import (
    ATTR_ENABLE_PRIVATE_API,
    DEFAULT_TARIFF,
    DOMAIN,
    LEGACY_ATTR_ENABLE_INJECTION_PRICE,
    is_valid_api_token,
)
from .forecast import ForecastHub
from .residual import Forecast

SERVICE_GET_RESIDUAL_FORECAST = "get_residual_forecast"


def _private_token(entry: ConfigEntry) -> str | None:
    """Check current consent, including migrated entries, before sharing data."""
    if entry.state is not ConfigEntryState.LOADED or entry.disabled_by is not None:
        return None
    api = getattr(getattr(entry, "runtime_data", None), "api", None)
    if api is None or api.using_private_api is not True:
        return None
    config = {**entry.data, **entry.options}
    enabled = config.get(ATTR_ENABLE_PRIVATE_API)
    if enabled is None:
        enabled = config.get(LEGACY_ATTR_ENABLE_INJECTION_PRICE)
    if enabled is not None and enabled is not True:
        return None
    token = config.get(CONF_API_TOKEN)
    return token if is_valid_api_token(token) else None


def _access(hass: HomeAssistant) -> tuple[tuple[int, int], str] | None:
    """Follow entry setup's effective consent, including migrated options."""
    selected = None
    rank = None
    for entry in hass.config_entries.async_entries(DOMAIN):
        token = _private_token(entry)
        if token is None:
            continue
        coordinator = entry.runtime_data
        priority = (coordinator.api.tariff != DEFAULT_TARIFF, entry.entry_id)
        if rank is None or priority < rank:
            selected = ((id(entry), id(coordinator)), token)
            rank = priority
    return selected


@singleton(f"{DOMAIN}_forecast")
def forecast_hub(hass: HomeAssistant) -> ForecastHub:
    """Share one cache and one sensor schedule across all private tariffs."""
    forecast = Forecast(lambda: _access(hass), lambda: async_get_clientsession(hass))
    return ForecastHub(hass, forecast, lambda entry: _private_token(entry) is not None)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register once without selecting an entry or requesting data at setup."""
    if hass.services.has_service(DOMAIN, SERVICE_GET_RESIDUAL_FORECAST):
        return
    forecast = forecast_hub(hass)

    async def get_residual_forecast(_call: ServiceCall) -> ServiceResponse:
        """Return complete Madrid days or an empty result for optional input."""
        return await forecast.read()

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_RESIDUAL_FORECAST,
        get_residual_forecast,
        schema=vol.Schema({}, extra=vol.PREVENT_EXTRA),
        supports_response=SupportsResponse.ONLY,
    )
