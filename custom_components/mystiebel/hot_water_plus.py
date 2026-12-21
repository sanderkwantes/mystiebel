"""Translate Home Assistant deadlines to the WWK device's own time base."""

from datetime import UTC, datetime, timedelta

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from .coordinator import DEVICE_TIME_REGISTER

END = 2394
REQUEST = 2487
DEFAULT_DURATION = timedelta(hours=72)


def _timestamp(value) -> int | None:
    """Reject missing, unset and out-of-range LocalTime values."""
    try:
        seconds = int(float(value))
        if seconds <= 0 or seconds == 1451602800:
            return None
        datetime.fromtimestamp(seconds, UTC)
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return seconds


def _now() -> datetime:
    return dt_util.utcnow().replace(second=0, microsecond=0)


def _device_end(coordinator, deadline: datetime | None) -> int:
    clock = _timestamp(coordinator.data.get(DEVICE_TIME_REGISTER))
    if clock is None or not coordinator.device_online:
        raise ServiceValidationError(
            "Hot Water Plus requires a valid online device clock"
        )
    if deadline is not None and deadline <= _now():
        raise ServiceValidationError("Choose a future Hot Water Plus end time")
    duration = (
        DEFAULT_DURATION
        if deadline is None
        else deadline - coordinator.device_time_observed
    )
    end = clock + int(duration.total_seconds())
    if end <= clock or _timestamp(end) is None:
        raise ServiceValidationError("Choose a valid future Hot Water Plus end time")
    return end


def requested(coordinator) -> bool:
    try:
        return float(coordinator.data.get(REQUEST)) == 1
    except (ValueError, TypeError):
        return False


def current_deadline(coordinator) -> datetime | None:
    """Display an active deadline in HA time, or the next one-shot choice."""
    now = _now()
    if not requested(coordinator):
        planned = coordinator.planned_hot_water_end
        return planned if planned and planned > now else None
    clock = _timestamp(coordinator.data.get(DEVICE_TIME_REGISTER))
    end = _timestamp(coordinator.data.get(END))
    if clock is None or end is None or end <= clock:
        return None
    try:
        return coordinator.device_time_observed + timedelta(seconds=end - clock)
    except OverflowError:
        return None


async def async_request(coordinator, enabled: bool) -> None:
    """Only explicit switch operations may change the request flag."""
    if enabled:
        if requested(coordinator) and current_deadline(coordinator) is not None:
            return
        planned = coordinator.planned_hot_water_end
        if planned and planned <= _now():
            coordinator.planned_hot_water_end = None
            raise ServiceValidationError(
                "The chosen Hot Water Plus end time has passed"
            )
        end = _device_end(coordinator, planned)
    else:
        end = 0
    if not await coordinator.async_set_values({END: end, REQUEST: int(enabled)}):
        raise HomeAssistantError("Could not send Hot Water Plus request")
    coordinator.planned_hot_water_end = None


async def async_set_deadline(coordinator, value: datetime) -> None:
    """Stage a one-shot deadline while off, or adjust an existing request."""
    deadline = dt_util.as_utc(value).replace(second=0, microsecond=0)
    end = _device_end(coordinator, deadline)
    if requested(coordinator):
        if not await coordinator.async_set_value(END, end):
            raise HomeAssistantError("Could not send Hot Water Plus end time")
    else:
        coordinator.planned_hot_water_end = deadline
        coordinator.async_update_listeners()
