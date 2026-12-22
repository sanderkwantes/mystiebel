"""Data update coordinator for the MyStiebel integration."""

import asyncio
import logging
from asyncio import Event, Lock
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .parameters import is_ventilation_profile

_LOGGER = logging.getLogger(__name__)

# The device pushes its clock (register 2391, "Device time") every minute while
# it is connected. The cloud keeps serving the last known values when the
# device drops off, so a clock that stops advancing is the only offline signal.
DEVICE_TIME_REGISTER = 2391
DEVICE_OFFLINE_AFTER = timedelta(minutes=10)

# The cloud drops a requested value if the device does not fetch it within
# 20 seconds; the device echoes an accepted value via valuesChanged.
WRITE_CONFIRM_TIMEOUT = 30  # seconds


def _same_value(a: Any, b: Any) -> bool:
    """Compare register values, treating 50 and 50.0 as equal."""
    try:
        return float(a) == float(b)
    except (TypeError, ValueError, OverflowError):
        return a == b


@dataclass
class PendingWrite:
    """One outstanding register write and its latest confirmed fallback."""

    requested: Any
    previous: Any
    cancel: Callable[[], None]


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
        self.ventilation = None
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
        # Until the device clock is seen advancing, count from startup: the
        # first snapshot after a restart may be stale cloud data.
        self.clock_advanced = False
        self._last_clock: float | None = None
        self._device_time_changed = dt_util.utcnow()
        self._device_was_online = True
        self.planned_hot_water_end: datetime | None = None
        self._pending_writes: dict[int, PendingWrite] = {}

    @property
    def clock_write_pending(self) -> bool:
        return DEVICE_TIME_REGISTER in self._pending_writes

    @property
    def device_time_observed(self) -> datetime:
        """HA minute corresponding to the last change of the WWK clock."""
        return self._device_time_changed.replace(second=0, microsecond=0)

    @property
    def device_online(self) -> bool:
        """Return True if the device clock advanced recently."""
        # Ventilation units and some firmware versions have no device clock.
        if DEVICE_TIME_REGISTER not in self.data:
            return True
        return dt_util.utcnow() - self._device_time_changed < DEVICE_OFFLINE_AFTER

    def _observe_clock(self, value: Any) -> None:
        """Require two distinct readings on the current connection."""
        try:
            seconds = float(value)
        except (ValueError, TypeError, OverflowError):
            return
        if not seconds.is_integer() or seconds <= 0 or seconds == 1451602800:
            return
        if self._last_clock is not None and seconds != self._last_clock:
            self.clock_advanced = True
            self._device_time_changed = dt_util.utcnow()
        self._last_clock = seconds

    def _log_device_online_change(self) -> None:
        """Log once when the device goes offline or comes back."""
        online = self.device_online
        if online == self._device_was_online:
            return
        self._device_was_online = online
        if online:
            _LOGGER.info("%s is sending data again", self.device_name)
        else:
            _LOGGER.warning(
                "No new data from %s since %s; marking its entities unavailable "
                "(device probably lost its cloud connection)",
                self.device_name,
                dt_util.as_local(self._device_time_changed).strftime("%H:%M"),
            )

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

            self._log_device_online_change()
            # Always deliver current data to HA, even if unchanged this cycle,
            # so entities never sit stale between valuesChanged pushes.
            self.async_set_updated_data(self.data.copy())
            return self.data.copy()

    def process_data_update(
        self, data_updates: list[dict[str, Any]], from_device: bool = True
    ) -> None:
        """Process incoming data updates in a thread-safe manner.

        from_device is False for the optimistic update after a write.
        """

        async def _update() -> None:
            async with self._data_lock:
                changed = False
                for update in data_updates:
                    register = update.get("registerIndex")
                    value = update.get("displayValue")
                    if register is not None:
                        if from_device:
                            pending = self._pending_writes.get(register)
                            if pending:
                                if _same_value(pending.requested, value):
                                    pending.cancel()
                                    del self._pending_writes[register]
                                else:
                                    pending.previous = value
                            if register == DEVICE_TIME_REGISTER:
                                self._observe_clock(value)
                        # Check if value actually changed
                        if self.data.get(register) != value:
                            self.data[register] = value
                            changed = True
                            _LOGGER.debug(
                                "Updated register %d: %s", register, value
                            )
                self._log_device_online_change()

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
            self._last_clock = None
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
        # Ventilation writes must go through the guarded mode control.
        if is_ventilation_profile(getattr(self, "model", "")):
            return False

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

        for register, value in values.items():
            self._track_write(register, value)
        # Only actual device readings may drive the clock and liveness sensors.
        optimistic = [
            field for field in message["params"]["fields"]
            if field["registerIndex"] != DEVICE_TIME_REGISTER
        ]
        if optimistic:
            self.process_data_update(optimistic, from_device=False)
        return True

    def _track_write(self, register_index: int, value: Any) -> None:
        """Retain the last confirmed value across overlapping writes."""
        pending = self._pending_writes.pop(register_index, None)
        previous = self.data.get(register_index)
        if pending:
            pending.cancel()
            previous = pending.previous
        if _same_value(previous, value):
            return

        @callback
        def on_timeout(_now):
            self._check_write_confirmed(register_index, write)

        cancel = async_call_later(self.hass, WRITE_CONFIRM_TIMEOUT, on_timeout)
        write = PendingWrite(value, previous, cancel)
        self._pending_writes[register_index] = write

    def cancel_pending_writes(self) -> None:
        """Discard outstanding timers when the entry unloads."""
        for pending in self._pending_writes.values():
            pending.cancel()
        self._pending_writes.clear()

    def _check_write_confirmed(self, register_index: int, pending: PendingWrite) -> None:
        """Revert a write the device did not confirm in time."""
        if self._pending_writes.get(register_index) is not pending:
            return
        del self._pending_writes[register_index]
        value, previous = pending.requested, pending.previous
        _LOGGER.warning(
            "%s did not confirm setting register %d to %s within %d s; "
            "the change was probably lost",
            self.device_name,
            register_index,
            value,
            WRITE_CONFIRM_TIMEOUT,
        )
        if register_index == DEVICE_TIME_REGISTER:
            # Clock writes are never optimistic. Re-enable the sync button.
            self.async_update_listeners()
            return
        if not _same_value(self.data.get(register_index), value):
            return  # the device has reported another value meanwhile; keep it
        self.process_data_update(
            [{"registerIndex": register_index, "displayValue": previous}],
            from_device=False,
        )
