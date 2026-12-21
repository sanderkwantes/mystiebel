"""WWK clock readings and opt-in synchronization with Home Assistant."""

import logging
from datetime import UTC, datetime, timedelta

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .coordinator import DEVICE_TIME_REGISTER

AUTO_SYNC = "auto_sync_clock"
DRIFT_LIMIT_MINUTES = 1
_LOGGER = logging.getLogger(__name__)


def supports_sync(coordinator) -> bool:
    """Only enable writes on WWK profiles with a writable clock."""
    if coordinator is None or not coordinator.model.upper().startswith("WWK"):
        return False
    param = coordinator.parameters.get(DEVICE_TIME_REGISTER, {})
    return "read_write" in param.get("access", [])


def local_minutes(now: datetime) -> int:
    """The device encodes local wall time as seconds from a naive epoch."""
    wall = dt_util.as_local(now).replace(tzinfo=UTC, second=0, microsecond=0)
    return int(wall.timestamp()) // 60


def clock_minutes(coordinator) -> int | None:
    raw = coordinator.data.get(DEVICE_TIME_REGISTER)
    try:
        seconds = float(raw)
        if not seconds.is_integer() or seconds <= 0 or seconds == 1451602800:
            return None
        datetime.fromtimestamp(seconds, UTC)
        return int(seconds) // 60
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def device_time(coordinator) -> datetime | None:
    """Interpret wall time in the HA zone, including the repeated autumn hour."""
    minutes = clock_minutes(coordinator)
    if minutes is None:
        return None
    local = dt_util.as_local(coordinator.device_time_observed)
    wall = datetime.fromtimestamp(minutes * 60, UTC)
    return wall.replace(tzinfo=local.tzinfo, fold=local.fold)


def drift_minutes(coordinator) -> int | None:
    """Positive values mean the device runs ahead."""
    minutes = clock_minutes(coordinator)
    if minutes is None:
        return None
    return minutes - local_minutes(coordinator.device_time_observed)


def can_sync(coordinator) -> bool:
    """Require a recently ticking device, not just a cached cloud snapshot."""
    return (
        supports_sync(coordinator)
        and coordinator.clock_advanced
        and coordinator.device_online
        and dt_util.utcnow() - coordinator.device_time_observed < timedelta(minutes=3)
        and coordinator.ws is not None
        and not coordinator.ws.closed
        and clock_minutes(coordinator) is not None
        and not coordinator.clock_write_pending
    )


async def async_sync_clock(coordinator, *, automatic: bool = False) -> None:
    if not can_sync(coordinator):
        if automatic:
            return
        raise ServiceValidationError("Wait for a live WWK clock reading before syncing")
    if automatic:
        drift = drift_minutes(coordinator)
        if drift is None or abs(drift) <= DRIFT_LIMIT_MINUTES:
            return
        # Moving the clock can change the remaining duration of an active request.
        try:
            if any(float(coordinator.data.get(idx)) != 0 for idx in (2487, 2488)):
                return
        except (ValueError, TypeError):
            return
    target = local_minutes(dt_util.utcnow()) * 60
    if not await coordinator.async_set_value(DEVICE_TIME_REGISTER, target):
        raise HomeAssistantError("Could not send the WWK clock update")


def setup_clock_sync(hass, entry, coordinator) -> None:
    """Schedule one local daily check per explicitly opted-in WWK entry."""
    if entry.options.get(AUTO_SYNC) is not True or not supports_sync(coordinator):
        return

    async def daily_check(_now):
        if entry.options.get(AUTO_SYNC) is not True:
            return
        try:
            await async_sync_clock(coordinator, automatic=True)
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Automatic clock sync failed for %s: %s", coordinator.device_name, err
            )

    entry.async_on_unload(
        async_track_time_change(hass, daily_check, hour=4, minute=15, second=0)
    )
