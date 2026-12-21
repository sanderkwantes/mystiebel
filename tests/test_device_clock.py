"""Simulate WWK wall-clock readings, the manual button and the daily schedule."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.mystiebel import device_clock as clock
from custom_components.mystiebel.button import SyncClockButton
from custom_components.mystiebel.sensor import ClockDriftSensor, MyStiebelSensor

ZONE = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 22, 3, 15, 25, tzinfo=UTC)
TARGET = int(datetime(2026, 12, 22, 4, 15, tzinfo=UTC).timestamp())


@pytest.fixture
def device(monkeypatch):
    monkeypatch.setattr(clock.dt_util, "utcnow", lambda: NOW)
    monkeypatch.setattr(clock.dt_util, "as_local", lambda dt: dt.astimezone(ZONE))
    return SimpleNamespace(
        model="WWK",
        device_name="Test WWK",
        installation_id="123",
        parameters={2391: {"access": ["read_write"], "data_type": "LocalTime"}},
        data={2391: str(TARGET - 600) + ".0000", 2487: 0, 2488: "0.0000"},
        device_time_observed=NOW.replace(second=0),
        clock_advanced=True,
        device_online=True,
        last_update_success=True,
        clock_write_pending=False,
        ws=SimpleNamespace(closed=False),
        async_set_value=AsyncMock(return_value=True),
    )


def test_diagnostics_use_local_wall_time(device):
    sensor = MyStiebelSensor(device, 2391, device.parameters[2391])
    assert sensor.unique_id == "mystiebel_123_2391"
    assert sensor.native_value.isoformat() == "2026-12-22T04:05:00+01:00"
    assert ClockDriftSensor(device).native_value == -10


@pytest.mark.parametrize(
    ("instant", "hour", "fold"),
    [
        (datetime(2026, 3, 29, 0, 30, tzinfo=UTC), 1, 0),
        (datetime(2026, 3, 29, 1, 30, tzinfo=UTC), 3, 0),
        (datetime(2026, 10, 25, 0, 30, tzinfo=UTC), 2, 0),
        (datetime(2026, 10, 25, 1, 30, tzinfo=UTC), 2, 1),
    ],
)
def test_daylight_saving(device, instant, hour, fold):
    device.device_time_observed = instant
    device.data[2391] = clock.local_minutes(instant) * 60
    assert datetime.fromtimestamp(device.data[2391], UTC).hour == hour
    assert clock.device_time(device).fold == fold
    assert clock.device_time(device).astimezone(UTC) == instant
    assert clock.drift_minutes(device) == 0


@pytest.mark.parametrize(
    "value", [None, "0.0000", 1451602800, -1, "bad", "inf", "nan", 1e30]
)
async def test_invalid_clock_is_unknown_and_never_written(device, value):
    device.data[2391] = value
    assert clock.drift_minutes(device) is None
    assert clock.device_time(device) is None
    await clock.async_sync_clock(device, automatic=True)
    with pytest.raises(ServiceValidationError):
        await SyncClockButton(device).async_press()
    device.async_set_value.assert_not_awaited()


@pytest.mark.parametrize("offset", [-360, -3, -2, -1, 0, 1, 2, 3, 360])
async def test_daily_threshold_in_both_directions(device, offset):
    device.data[2391] = TARGET + offset * 60
    await clock.async_sync_clock(device, automatic=True)
    if abs(offset) > 1:
        device.async_set_value.assert_awaited_once_with(2391, TARGET)
    else:
        device.async_set_value.assert_not_awaited()


@pytest.mark.parametrize(
    "register,value", [(2487, 1), (2488, 1), (2487, None), (2488, "bad")]
)
async def test_skip_automatic_sync_when_plus_active_or_unknown(device, register, value):
    device.data[register] = value
    await clock.async_sync_clock(device, automatic=True)
    device.async_set_value.assert_not_awaited()


@pytest.mark.parametrize(
    "settings",
    [
        {"clock_advanced": False},
        {"device_online": False},
        {"ws": None},
        {"ws": SimpleNamespace(closed=True)},
        {"device_time_observed": NOW - timedelta(minutes=3)},
        {"clock_write_pending": True},
        {"model": "LWZx80"},
        {"parameters": {2391: {"access": ["read"]}}},
    ],
)
async def test_unavailable_clock_blocks_both_paths(device, settings):
    vars(device).update(settings)
    button = SyncClockButton(device)
    assert not button.available
    with pytest.raises(ServiceValidationError):
        await button.async_press()
    await clock.async_sync_clock(device, automatic=True)
    device.async_set_value.assert_not_awaited()


async def test_manual_sync_ignores_threshold_and_surfaces_failure(device):
    device.data[2391] = TARGET + 60
    device.async_set_value.return_value = False
    with pytest.raises(HomeAssistantError):
        await SyncClockButton(device).async_press()
    device.async_set_value.assert_awaited_once_with(2391, TARGET)


async def test_daily_check_opt_in_and_cleanup(device, monkeypatch):
    track = MagicMock()
    monkeypatch.setattr(clock, "async_track_time_change", track)
    entry = MagicMock()
    hass = MagicMock()
    for options in ({}, {clock.AUTO_SYNC: False}, {clock.AUTO_SYNC: "false"}):
        entry.options = options
        clock.setup_clock_sync(hass, entry, device)
    track.assert_not_called()
    entry.options = {clock.AUTO_SYNC: True}
    clock.setup_clock_sync(hass, entry, device)
    track.assert_called_once()
    assert track.call_args.kwargs == {"hour": 4, "minute": 15, "second": 0}
    entry.async_on_unload.assert_called_once_with(track.return_value)
    device.async_set_value.assert_not_awaited()
    daily = track.call_args.args[1]
    await daily(NOW)
    device.async_set_value.assert_awaited_once_with(2391, TARGET)
    entry.options = {}
    await daily(NOW)
    assert device.async_set_value.await_count == 1
