"""Helper functions to relate sensors keys and unique ids."""

from homeassistant.helpers.entity_registry import RegistryEntry

from .aiopvpc.const import (
    ALL_SENSORS,
    KEY_ADJUSTMENT,
    KEY_INDEXED,
    KEY_INJECTION,
    KEY_MAG,
    KEY_OMIE,
    KEY_PVPC,
    LEGACY_TARIFFS,
    TARIFFS,
)

_KEY_REFERENCE_PVPC = "PVPC_REFERENCE"
_PVPC_DIAGNOSTICS = {"pvpc_data_id", "pvpc_api_source", "pvpc_price_mode"}


def get_enabled_sensor_keys(
    using_private_api: bool,
    entries: list[RegistryEntry],
    enable_private_api: bool,
    *,
    unique_id: str | None = None,
    price_mode: str = "pvpc",
    show_reference_price: bool = False,
) -> set[str]:
    """Resolve first-refresh dependencies, ignoring obsolete reference entities."""
    if not using_private_api or not enable_private_api:
        return {KEY_PVPC}

    # Entries are scoped to this config entry. Older entries can have a legacy
    # tariff prefix, and entries without a tariff ID use the entry ID instead.
    prefixes = (unique_id,) if unique_id else (*TARIFFS, *LEGACY_TARIFFS)
    enabled = {}
    for entry in entries:
        for prefix in prefixes:
            if entry.unique_id == prefix:
                enabled[KEY_PVPC] = not entry.disabled
                break
            if entry.unique_id.startswith(f"{prefix}_"):
                key = entry.unique_id[len(prefix) + 1 :]
                enabled[key] = not entry.disabled
                break

    # Derived price and tariff entities depend on PVPC even with Current Price off.
    keys: set[str] = set()
    if enabled.get(KEY_PVPC, True) or any(
        active and key.startswith("pvpc_") and key not in _PVPC_DIAGNOSTICS
        for key, active in enabled.items()
    ):
        keys.add(KEY_PVPC)
    if enabled.get(KEY_INJECTION, enabled.get("INYECTION", True)):
        keys.add(KEY_INJECTION)
    for key in (KEY_MAG, KEY_OMIE):
        if enabled.get(key):
            keys.add(key)
    if price_mode == "indexed" and enabled.get(KEY_PVPC, True):
        keys.add(KEY_ADJUSTMENT)
    if show_reference_price:
        if price_mode == "pvpc" and enabled.get(KEY_INDEXED, True):
            keys.update((KEY_PVPC, KEY_ADJUSTMENT))
        elif price_mode == "indexed" and enabled.get(_KEY_REFERENCE_PVPC, True):
            keys.add(KEY_PVPC)
    # A diagnostics-only entry still needs a successful initial refresh.
    return keys or {KEY_PVPC}


def make_sensor_unique_id(config_entry_id: str | None, sensor_key: str) -> str:
    """Generate unique_id for each sensor kind and config entry."""
    assert sensor_key in ALL_SENSORS or sensor_key in {KEY_INDEXED, _KEY_REFERENCE_PVPC}
    assert config_entry_id is not None
    if sensor_key == KEY_PVPC:
        # for old compatibility
        return config_entry_id
    return f"{config_entry_id}_{sensor_key}"
