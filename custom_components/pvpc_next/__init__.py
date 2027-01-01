"""The PVPC Next integration to collect Spain official electric prices."""

import logging

from homeassistant.const import CONF_API_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .aiopvpc.const import TARIFF_ALIASES, normalize_tariff
from .coordinator import ElecPricesDataUpdateCoordinator, PVPCConfigEntry
from .helpers import get_enabled_sensor_keys
from .services import async_setup_services
from .const import (
    ATTR_ENABLE_PRIVATE_API,
    ATTR_HOLIDAY_SOURCE,
    ATTR_PRICE_MODE,
    ATTR_SHOW_REFERENCE_PRICE,
    ATTR_POWER_P1,
    ATTR_POWER_P3,
    ATTR_TARIFF,
    DEFAULT_HOLIDAY_SOURCE,
    DEFAULT_PRICE_MODE,
    DEFAULT_SHOW_REFERENCE_PRICE,
    DEFAULT_ENABLE_PRIVATE_API,
    DOMAIN,
    LEGACY_ATTR_ENABLE_INJECTION_PRICE,
    LEGACY_ATTR_POWER,
    LEGACY_ATTR_POWER_P2_P3,
    LEGACY_ATTR_POWER_P3,
    is_valid_api_token,
    normalize_holiday_source,
    normalize_price_mode,
    UPDATE_FREQUENCY_BY_SENSOR,
)

_LOGGER = logging.getLogger(__name__)
_DEPENDENCY_LOGGERS: tuple[str, ...] = (
    "custom_components.pvpc_next.aiopvpc",
    "custom_components.pvpc_next.pvpc_holidays",
    "custom_components.pvpc_next.pvpc_holidays.core",
)

PLATFORMS: list[Platform] = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register optional response actions before config entries are loaded."""
    async_setup_services(hass)
    return True


def _sync_dependency_log_levels() -> None:
    """Align dependency logger levels with integration logger level."""
    integration_level = _LOGGER.getEffectiveLevel()
    for logger_name in _DEPENDENCY_LOGGERS:
        dependency_logger = logging.getLogger(logger_name)
        if (
            dependency_logger.level == logging.NOTSET
            or dependency_logger.level > integration_level
        ):
            dependency_logger.setLevel(integration_level)


async def async_setup_entry(hass: HomeAssistant, entry: PVPCConfigEntry) -> bool:
    """Set up pvpc hourly pricing from a config entry."""
    _sync_dependency_log_levels()
    entity_registry = er.async_get(hass)
    config = {**entry.data, **entry.options}
    api_token = config.get(CONF_API_TOKEN)
    enable_private_api = config.get(ATTR_ENABLE_PRIVATE_API)
    if enable_private_api is None:
        enable_private_api = config.get(LEGACY_ATTR_ENABLE_INJECTION_PRICE)
    if enable_private_api is None:
        enable_private_api = (
            bool(api_token) if api_token else DEFAULT_ENABLE_PRIVATE_API
        )
    if enable_private_api and not is_valid_api_token(api_token):
        raise ConfigEntryAuthFailed
    use_private_api = bool(enable_private_api)
    price_mode = normalize_price_mode(config.get(ATTR_PRICE_MODE, DEFAULT_PRICE_MODE))
    show_reference_price = config.get(
        ATTR_SHOW_REFERENCE_PRICE, DEFAULT_SHOW_REFERENCE_PRICE
    )
    sensor_keys = get_enabled_sensor_keys(
        using_private_api=use_private_api,
        entries=er.async_entries_for_config_entry(entity_registry, entry.entry_id),
        enable_private_api=enable_private_api,
        unique_id=entry.unique_id or entry.entry_id,
        price_mode=price_mode,
        show_reference_price=show_reference_price,
    )
    coordinator = ElecPricesDataUpdateCoordinator(
        hass, entry, sensor_keys, use_private_api
    )
    _LOGGER.debug(
        "PVPC Next config price_mode=%s holiday_source=%s "
        "use_private_api=%s sensor_keys=%s entry_version=%s",
        coordinator.price_mode,
        coordinator.holiday_source,
        use_private_api,
        sorted(sensor_keys),
        entry.version,
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    _apply_update_frequency_disables(entity_registry, entry, config)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _apply_update_frequency_disables(
    entity_registry: er.EntityRegistry,
    entry: PVPCConfigEntry,
    config: dict,
) -> None:
    """Disable/enable minute-update sensors based on options."""
    for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        if entity.disabled_by not in (None, er.RegistryEntryDisabler.INTEGRATION):
            continue
        for sensor_key, option_key in UPDATE_FREQUENCY_BY_SENSOR.items():
            if entity.unique_id.endswith(f"_{sensor_key}"):
                disabled_by = (
                    er.RegistryEntryDisabler.INTEGRATION
                    if config.get(option_key) == "disabled"
                    else None
                )
                if entity.disabled_by != disabled_by:
                    entity_registry.async_update_entity(
                        entity.entity_id, disabled_by=disabled_by
                    )
                break


async def async_unload_entry(hass: HomeAssistant, entry: PVPCConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: PVPCConfigEntry) -> bool:
    """Migrate old config entries to the current schema."""
    if entry.version >= 7:
        return entry.version == 7

    data = {**entry.data}
    options = {**entry.options}

    for store in (data, options):
        tariff = store.get(ATTR_TARIFF)
        if tariff:
            normalized = normalize_tariff(tariff)
            if normalized != tariff:
                store[ATTR_TARIFF] = normalized

        if LEGACY_ATTR_POWER in store:
            if ATTR_POWER_P1 not in store:
                store[ATTR_POWER_P1] = store[LEGACY_ATTR_POWER]
            store.pop(LEGACY_ATTR_POWER, None)

        if LEGACY_ATTR_POWER_P2_P3 in store:
            if ATTR_POWER_P3 not in store:
                store[ATTR_POWER_P3] = store[LEGACY_ATTR_POWER_P2_P3]
            store.pop(LEGACY_ATTR_POWER_P2_P3, None)
        if LEGACY_ATTR_POWER_P3 in store and ATTR_POWER_P3 not in store:
            store[ATTR_POWER_P3] = store[LEGACY_ATTR_POWER_P3]
        if LEGACY_ATTR_ENABLE_INJECTION_PRICE in store:
            if ATTR_ENABLE_PRIVATE_API not in store:
                store[ATTR_ENABLE_PRIVATE_API] = store[
                    LEGACY_ATTR_ENABLE_INJECTION_PRICE
                ]
            store.pop(LEGACY_ATTR_ENABLE_INJECTION_PRICE, None)

        if ATTR_HOLIDAY_SOURCE in store:
            holiday_source = store.get(ATTR_HOLIDAY_SOURCE)
            normalized_holiday_source = normalize_holiday_source(holiday_source)
            if holiday_source != normalized_holiday_source:
                store[ATTR_HOLIDAY_SOURCE] = normalized_holiday_source

    if ATTR_HOLIDAY_SOURCE not in options and ATTR_HOLIDAY_SOURCE not in data:
        data[ATTR_HOLIDAY_SOURCE] = DEFAULT_HOLIDAY_SOURCE
    unique_id = entry.unique_id
    updated_unique_id = TARIFF_ALIASES.get(unique_id, unique_id)
    if (
        updated_unique_id != unique_id
        and hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, updated_unique_id
        )
        is not None
    ):
        _LOGGER.error("Cannot migrate tariff because another entry already uses it")
        return False

    # Check all targets before changing any registry entries.
    entity_registry = er.async_get(hass)
    entity_entries = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    renames: dict[str, str] = {}
    key_migrations = {
        "pvpc_hours_to_next_period": "pvpc_next_period_in",
        "pvpc_next_better_price": "pvpc_next_best_price",
        "pvpc_time_to_better_price": "pvpc_time_to_next_best",
        "pvpc_better_price_level": "pvpc_next_best_price_level",
        "pvpc_power_period": "pvpc_current_power_period",
    }
    for entity in entity_entries:
        new_unique_id = entity.unique_id
        for legacy_tariff, new_tariff in TARIFF_ALIASES.items():
            if new_unique_id == legacy_tariff:
                new_unique_id = new_tariff
                break
            if new_unique_id.startswith(f"{legacy_tariff}_"):
                new_unique_id = f"{new_tariff}{new_unique_id[len(legacy_tariff) :]}"
                break
        if new_unique_id.endswith("_INYECTION"):
            new_unique_id = new_unique_id.replace("_INYECTION", "_INJECTION")
        for old_key, new_key in key_migrations.items():
            suffix = f"_{old_key}"
            if new_unique_id.endswith(suffix):
                new_unique_id = f"{new_unique_id[: -len(suffix)]}_{new_key}"
                break
        if new_unique_id != entity.unique_id:
            if (
                new_unique_id in renames
                or entity_registry.async_get_entity_id(
                    entity.domain, entity.platform, new_unique_id
                )
                is not None
            ):
                _LOGGER.error(
                    "Cannot migrate tariff because a sensor ID is already in use"
                )
                return False
            renames[new_unique_id] = entity.entity_id

    for new_unique_id, entity_id in renames.items():
        entity_registry.async_update_entity(entity_id, new_unique_id=new_unique_id)
    hass.config_entries.async_update_entry(
        entry, data=data, options=options, unique_id=updated_unique_id, version=7
    )
    return True
