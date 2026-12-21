"""Data update coordinator for the MyStiebel integration."""

import asyncio
import logging
from asyncio import Event, Lock
from datetime import datetime, timedelta
from typing import Any

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
DEVICE_TIME_REGISTER = 2391


class MyStiebelCoordinator(DataUpdateCoordinator):
    def __init__(
        self,
        hass,
        session,
        token: str,
        installation_id: str,
        client_id: str,
        device_name: str,
        model: str,
        sw_version: str | None,
        mac_address: str | None,
        bath_volume: int,
        shower_output: int,
    ) -> None:
        """Initialize the MyStiebel coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_method=self._async_update_data,
            update_interval=timedelta(minutes=1),
        )
        self.session = session
        self.token = token
        self.installation_id = installation_id
        self.client_id = client_id
        self.device_name = device_name
        self.model = model
        self.sw_version = sw_version
        self.mac_address = mac_address
        self.bath_volume = bath_volume
        self.shower_output = shower_output
        self.entities: dict[str, Any] = {}
        self.data: dict[int, Any] = {}
        self.parameters: dict[int, Any] = {}
        self.alarms: dict[int, Any] = {}
        self.active_fields: list[int] = []
        self.ready_event = Event()
        self.ws = None
        self._data_lock = Lock()
        self._last_ha_update = datetime.now()
        self._stale_threshold = timedelta(seconds=60)  # Update HA at least every minute

        self.planned_hot_water_end: datetime | None = None
        self.clock_advanced = False
        self._clock_seen = False
        self._last_clock: float | None = None
        self._device_time_changed = dt_util.utcnow()
        self._clock_pending_until: datetime | None = None

    @property
    def clock_write_pending(self) -> bool:
        return (
            self._clock_pending_until is not None
            and dt_util.utcnow() < self._clock_pending_until
        )

    @property
    def device_time_observed(self) -> datetime:
        """HA minute corresponding to the last change of the WWK clock."""
        return self._device_time_changed.replace(second=0, microsecond=0)

    @property
    def device_online(self) -> bool:
        return dt_util.utcnow() - self._device_time_changed < timedelta(minutes=10)

    def _observe_clock(self, value: Any) -> None:
        """Require two distinct readings on the current connection."""
        try:
            seconds = float(value)
        except (ValueError, TypeError):
            return
        if not seconds.is_integer() or seconds <= 0 or seconds == 1451602800:
            return
        if self._clock_seen and seconds != self._last_clock:
            self.clock_advanced = True
            self._device_time_changed = dt_util.utcnow()
            self._clock_pending_until = None
        self._last_clock = seconds
        self._clock_seen = True

    async def _async_update_data(self) -> dict[int, Any]:
        """Fetch fresh data from the MyStiebel WebSocket or return last snapshot."""
        async with self._data_lock:
            if self.ws and not self.ws.closed:
                try:
                    from .websocket_client import GET_VALUES_MSG

                    message = GET_VALUES_MSG(
                        self.installation_id,
                        list(self.active_fields) if self.active_fields else [],
                    )
                    await self.ws.send_json(message)
                    _LOGGER.debug("Sent getValues request via WebSocket")
                except Exception as err:
                    _LOGGER.error("Error sending getValues request: %s", err)
            else:
                _LOGGER.debug("WebSocket not connected during update poll")

            # Always deliver current data to HA, even if unchanged this cycle,
            # so entities never sit stale between valuesChanged pushes.
            self.async_set_updated_data(self.data.copy())
            return self.data.copy()

    def process_data_update(self, data_updates: list[dict[str, Any]]) -> None:
        """Process incoming data updates in a thread-safe manner."""
        async def _update() -> None:
            async with self._data_lock:
                changed = False
                for update in data_updates:
                    register = update.get("registerIndex")
                    value = update.get("displayValue")
                    if register is not None:
                        if register == DEVICE_TIME_REGISTER:
                            self._observe_clock(value)
                        # Check if value actually changed
                        if self.data.get(register) != value:
                            self.data[register] = value
                            changed = True
                            _LOGGER.debug(
                                "Updated register %d: %s", register, value
                            )

                # Update HA if data changed OR if last update was too long ago
                time_since_update = datetime.now() - self._last_ha_update
                should_update = changed or time_since_update > self._stale_threshold

                if should_update:
                    self.async_set_updated_data(self.data.copy())
                    self._last_ha_update = datetime.now()

                    if not changed:
                        _LOGGER.debug(
                            "Heartbeat update sent to HA (no data changes for %s seconds)",
                            int(time_since_update.total_seconds())
                        )

        # Schedule the update in the event loop
        task = asyncio.create_task(_update())
        task.add_done_callback(self._log_task_exception)

    @staticmethod
    def _log_task_exception(task: asyncio.Task) -> None:
        """Surface exceptions from process_data_update's background task.

        Without this, a parsing error in a single update is silently
        swallowed and no further values are processed until the next
        WebSocket reconnect.
        """
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            _LOGGER.error("Error processing data update: %s", exc, exc_info=exc)

    def set_websocket(self, ws: Any) -> None:
        """Set the WebSocket connection."""
        if self.ws is not ws:
            self.clock_advanced = False
            self._clock_seen = False
        self.ws = ws

    def set_token(self, token: str):
        """Update the authentication token."""
        self.token = token

    async def async_set_value(
        self, register_index: int, value: Any
    ) -> bool:
        """Send a single register through the grouped write path."""
        return await self.async_set_values({register_index: value})

    async def async_set_values(self, values: dict[int, Any]) -> bool:
        """Submit related fields in a single setValues message."""
        from .websocket_client import SET_VALUES_MSG

        if not self.ws or self.ws.closed:
            _LOGGER.error("WebSocket not available or closed. Cannot set values")
            return False

        message = SET_VALUES_MSG(self.installation_id, self.client_id, values)
        try:
            await self.ws.send_json(message)
        except Exception as err:
            _LOGGER.error("Failed to send registers %s: %s", list(values), err)
            return False

        if DEVICE_TIME_REGISTER in values:
            self._clock_pending_until = dt_util.utcnow() + timedelta(seconds=30)
        # Only actual device readings may drive the clock and liveness sensors.
        optimistic = [
            field for field in message["params"]["fields"]
            if field["registerIndex"] != DEVICE_TIME_REGISTER
        ]
        if optimistic:
            self.process_data_update(optimistic)
        return True
