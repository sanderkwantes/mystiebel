"""Opt-in ventilation control for the LWZx80 profile."""

import asyncio
import logging
from time import monotonic

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

from .websocket_client import GET_VALUES_MSG, SET_VALUES_MSG

_LOGGER = logging.getLogger(__name__)
ENABLE_VENTILATION = "enable_ventilation_control"
MODE = 2565
WRITE_INTERVAL = 10
VERIFY_DELAY = 40
BLOCKED = "Ventilation control is blocked. Check the unit and reload MyStiebel."


def _valid_field(field):
    return (
        isinstance(field, dict)
        and str(field.get("registerIndex")) == str(MODE)
        and field.get("errorCode") in (None, 0)
    )


class VentilationControl:
    """Serialize commands and verify the latest request without optimistic updates."""

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.blocked = False
        self._busy = False
        self._next_write = 0.0
        self._cancel_check = None

    @callback
    def close(self):
        """Disable stale controls and cancel scheduled verification on unload."""
        self.blocked = True
        if self._cancel_check:
            self._cancel_check()
            self._cancel_check = None

    async def async_set_mode(self, mode: int):
        if self.blocked:
            raise HomeAssistantError(BLOCKED)
        if type(mode) is not int or mode not in range(5):
            raise HomeAssistantError("Invalid ventilation mode.")
        if self._busy or monotonic() < self._next_write:
            raise HomeAssistantError(
                "Wait at least 10 seconds between ventilation changes."
            )

        self._busy = True
        self._next_write = monotonic() + WRITE_INTERVAL
        if self._cancel_check:
            self._cancel_check()
            self._cancel_check = None
        c = self.coordinator
        try:
            result = await c.websocket_client.async_request(
                SET_VALUES_MSG(c.installation_id, c.client_id, {MODE: mode})
            )
            if (
                not isinstance(result, list)
                or len(result) != 1
                or not _valid_field(result[0])
            ):
                raise ValueError("Unexpected ventilation acknowledgement")
        except asyncio.CancelledError:
            self.close()
            raise
        except Exception as err:
            self.close()
            c.async_update_listeners()
            raise HomeAssistantError(BLOCKED) from err
        finally:
            self._busy = False

        async def verify(_now):
            if self.blocked:
                return
            self._cancel_check = None
            self._busy = True
            try:
                result = await c.websocket_client.async_request(
                    GET_VALUES_MSG(c.installation_id, [MODE])
                )
                fields = result["fields"]
                if len(fields) != 1 or not _valid_field(fields[0]):
                    raise ValueError("Invalid ventilation reading")
                value = fields[0]["displayValue"]
                c.process_data_update([{"registerIndex": MODE, "displayValue": value}])
                if isinstance(value, bool) or float(value) != mode:
                    raise ValueError("Requested mode was not confirmed")
            except Exception:  # noqa: BLE001 - any failed verification must block writes
                self.close()
                c.async_update_listeners()
                _LOGGER.error("Could not verify ventilation mode. %s", BLOCKED)
            finally:
                self._busy = False

        if not self.blocked:
            self._cancel_check = async_call_later(c.hass, VERIFY_DELAY, verify)
