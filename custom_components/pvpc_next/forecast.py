"""HA lifecycle for shared mainland forecast updates."""

import asyncio
from collections.abc import Callable
from datetime import datetime
from random import uniform

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_utc_time_change
from homeassistant.helpers.start import async_at_started

from .residual import Forecast

Listener = Callable[[dict[str, float]], None]


class ForecastHub:
    """Keep the response action independent of optional hourly subscriptions."""

    def __init__(
        self,
        hass: HomeAssistant,
        forecast: Forecast,
        eligible: Callable[[ConfigEntry], bool],
    ) -> None:
        self._hass = hass
        self._forecast = forecast
        self._eligible = eligible
        self._listeners: dict[Listener, ConfigEntry] = {}
        self._stop_hour: Callable[[], None] | None = None
        self._cancel_delay: Callable[[], None] | None = None
        self._task: asyncio.Task | None = None
        self._changed = False
        self._actions = 0

    async def read(self) -> dict:
        """Return schema 1 and propagate new or withdrawn data immediately."""
        self._actions += 1
        try:
            response = await self._forecast.read()
            self._publish()
            return response
        finally:
            self._actions -= 1

    @callback
    def subscribe(self, entry: ConfigEntry, listener: Listener) -> Callable[[], None]:
        """Only HA entities actually added to the platform create demand."""
        self._listeners[listener] = entry
        if len(self._listeners) == 1:
            self._cancel_start = async_at_started(self._hass, self._start)
        else:
            self.entry_changed()

        @callback
        def remove() -> None:
            del self._listeners[listener]
            if self._listeners:
                return
            self._cancel_start()
            if self._stop_hour:
                self._stop_hour()
                self._stop_hour = None
            self._clear_delay()
            if self._task and not self._actions:
                self._task.cancel()
                self._task = None

        return remove

    @callback
    def _start(self, hass: HomeAssistant) -> None:
        self._stop_hour = async_track_utc_time_change(
            hass, self._hour, minute=0, second=0
        )
        self.entry_changed()

    def _publish(self) -> bool:
        """Use Madrid time at publication, even if an HTTP request crossed an hour."""
        if not self._listeners:
            return False
        values = self._forecast.current_hour()
        for listener, entry in tuple(self._listeners.items()):
            listener(values if self._eligible(entry) else {})
        if values:
            self._clear_delay()
        return bool(values)

    def _clear_delay(self) -> None:
        if self._cancel_delay:
            self._cancel_delay()
            self._cancel_delay = None

    @callback
    def _hour(self, now: datetime) -> None:
        self._clear_delay()
        if not self._publish():
            # Spread cache misses across installations, especially at midnight.
            self._delay(uniform(1, 30), retry=True)

    def _delay(self, seconds: float, *, retry: bool) -> None:
        @callback
        def resume(now: datetime) -> None:
            self._cancel_delay = None
            self._schedule(retry=retry)

        self._cancel_delay = async_call_later(self._hass, seconds, resume)

    @callback
    def entry_changed(self) -> None:
        """The preferred private tariff may have loaded or begun unloading."""
        self._schedule(retry=True)

    def _schedule(self, *, retry: bool) -> None:
        if not self._stop_hour:
            return
        if self._task and not self._task.done():
            self._changed = True
            return
        self._task = self._hass.async_create_task(
            self._refresh(retry), eager_start=False
        )

    def _sensor_demand(self) -> bool:
        return any(map(self._eligible, self._listeners.values()))

    async def _refresh(self, retry: bool) -> None:
        while self._listeners:
            self._changed = False
            if self._publish() or not self._sensor_demand():
                return
            await self._forecast.read(sensor_demand=self._sensor_demand)
            if self._changed:
                # A different tariff may now supply the credential.
                continue
            if (
                not self._publish()
                and self._listeners
                and retry
                and not self._cancel_delay
            ):
                self._delay(310, retry=False)
            return
