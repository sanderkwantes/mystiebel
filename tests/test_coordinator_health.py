"""Tests for device-offline detection and write confirmation in the coordinator.

The cloud keeps serving the last known values when the device loses its
connection, and silently drops writes the device does not fetch within 20 s.
"""

import asyncio
import logging
from asyncio import Lock
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from homeassistant.util import dt as dt_util

from custom_components.mystiebel import coordinator as coord_mod
from custom_components.mystiebel.coordinator import (
    DEVICE_OFFLINE_AFTER,
    DEVICE_TIME_REGISTER,
    MyStiebelCoordinator,
)
from custom_components.mystiebel.datetime import HotWaterPlusEnd
from custom_components.mystiebel.switch import MyStiebelSwitch


class FakeWebSocket:
    closed = False

    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


@pytest.fixture
def clock(monkeypatch):
    now = [dt_util.utcnow()]
    monkeypatch.setattr(coord_mod.dt_util, "utcnow", lambda: now[0])
    return now


@pytest.fixture
def timers(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        coord_mod,
        "async_call_later",
        lambda hass, delay, action: scheduled.append(action) or (lambda: None),
    )
    return scheduled


@pytest.fixture
def coordinator(clock):
    c = MyStiebelCoordinator.__new__(MyStiebelCoordinator)
    c.hass = None
    c.device_name = "WWK"
    c.installation_id = "1"
    c.client_id = "client"
    c.data = {}
    c.ws = FakeWebSocket()
    c._data_lock = Lock()
    c._last_ha_update = coord_mod.datetime.now()
    c._stale_threshold = timedelta(seconds=60)
    c._last_clock = None
    c.clock_advanced = False
    c._device_time_changed = clock[0]
    c._device_was_online = True
    c._pending_writes = {}
    c.published = []
    c.async_set_updated_data = lambda data: c.published.append(data)
    return c


async def _process(c, updates, **kwargs):
    c.process_data_update(updates, **kwargs)
    await asyncio.sleep(0)  # let the scheduled update task run
    await asyncio.sleep(0)


def _time(value):
    return [{"registerIndex": DEVICE_TIME_REGISTER, "displayValue": value}]


async def test_offline_when_device_clock_stops(coordinator, clock, caplog):
    await _process(coordinator, _time(1000.0))
    await _process(coordinator, _time(1060.0))
    assert coordinator.device_online

    clock[0] += DEVICE_OFFLINE_AFTER
    with caplog.at_level(logging.WARNING):
        await _process(coordinator, [{"registerIndex": 15, "displayValue": 45.2}])
    assert not coordinator.device_online
    assert "No new data from WWK" in caplog.text

    await _process(coordinator, _time(1120.0))
    assert coordinator.device_online


async def test_first_snapshot_does_not_count_as_alive(coordinator, clock):
    # After a restart the cloud may serve a stale device time.
    clock[0] += DEVICE_OFFLINE_AFTER - timedelta(seconds=1)
    await _process(coordinator, _time(1000.0))
    clock[0] += timedelta(seconds=1)
    assert not coordinator.device_online


async def test_repeated_identical_clock_does_not_count_as_alive(coordinator, clock):
    await _process(coordinator, _time(1000.0))
    clock[0] += DEVICE_OFFLINE_AFTER
    await _process(coordinator, _time(1000.0))
    assert not coordinator.device_online


async def test_unconfirmed_write_is_reverted(coordinator, timers, caplog):
    coordinator.data[2387] = 53.0
    assert await coordinator.async_set_value(2387, 50)
    await asyncio.sleep(0)
    assert coordinator.data[2387] == 50

    with caplog.at_level(logging.WARNING):
        timers[0](None)
        await asyncio.sleep(0)
    assert coordinator.data[2387] == 53.0
    assert "did not confirm setting register 2387 to 50" in caplog.text


async def test_confirmed_write_is_kept(coordinator, timers, caplog):
    coordinator.data[2387] = 53.0
    await coordinator.async_set_value(2387, 50)
    await _process(coordinator, [{"registerIndex": 2387, "displayValue": 50.0}])

    with caplog.at_level(logging.WARNING):
        timers[0](None)
        await asyncio.sleep(0)
    assert coordinator.data[2387] == 50.0
    assert "did not confirm" not in caplog.text


async def test_unchanged_write_needs_no_confirmation(coordinator, timers):
    coordinator.data[2387] = 50.0
    await coordinator.async_set_value(2387, 50)
    assert timers == []


async def test_newer_value_from_device_is_not_overwritten(coordinator, timers):
    coordinator.data[2387] = 53.0
    await coordinator.async_set_value(2387, 50)
    await _process(coordinator, [{"registerIndex": 2387, "displayValue": 65.0}])

    timers[0](None)
    await asyncio.sleep(0)
    assert coordinator.data[2387] == 65.0


async def test_profile_without_clock_stays_available(coordinator, clock):
    await _process(coordinator, [{"registerIndex": 2553, "displayValue": 50}])
    clock[0] += DEVICE_OFFLINE_AFTER
    assert coordinator.device_online


async def test_overlapping_writes_restore_last_confirmed_value(coordinator, timers):
    coordinator.data[2387] = 53
    for value in (50, 51, 50):
        await coordinator.async_set_value(2387, value)
        await asyncio.sleep(0)
    timers[0](None)
    await asyncio.sleep(0)
    assert coordinator.data[2387] == 50
    timers[-1](None)
    await asyncio.sleep(0)
    assert coordinator.data[2387] == 53


async def test_unload_discards_pending_writes(coordinator, timers):
    coordinator.data[2387] = 53
    await coordinator.async_set_value(2387, 50)
    await asyncio.sleep(0)
    coordinator.cancel_pending_writes()
    timers[0](None)
    await asyncio.sleep(0)
    assert coordinator.data[2387] == 50


@pytest.fixture
def plus(coordinator, timers):
    coordinator.data = {2391: "1711479480.0000", 2394: "0.0000", 2487: "0.0000"}
    coordinator.planned_hot_water_end = None
    coordinator.async_update_listeners = MagicMock()
    return MyStiebelSwitch(coordinator, 2487, {}), HotWaterPlusEnd(coordinator)


async def test_partial_confirmation_reverts_only_missing_field(
    coordinator, plus, timers
):
    switch, end = plus
    await switch.async_turn_on()
    await _process(coordinator, [{"registerIndex": 2487, "displayValue": "1.0000"}])
    for timeout in timers:
        timeout(None)
    await asyncio.sleep(0)
    assert switch.is_on
    assert end.native_value is None
    assert coordinator.data[2394] == "0.0000"
    assert not coordinator._pending_writes


async def test_reconnect_requires_two_distinct_valid_clock_samples(coordinator, clock):
    await _process(coordinator, _time(1000))
    await _process(coordinator, _time(1060))
    assert coordinator.clock_advanced
    coordinator.set_websocket(FakeWebSocket())
    clock[0] += DEVICE_OFFLINE_AFTER
    for value in (1120, "1120.0000", None, 0, "invalid", 1451602800, 1120):
        await _process(coordinator, _time(value))
        assert not coordinator.clock_advanced
        assert not coordinator.device_online
    await _process(coordinator, _time(1180))
    assert coordinator.clock_advanced
    assert coordinator.device_online


async def test_clock_timeout_has_no_optimistic_reading(coordinator, timers):
    coordinator.async_update_listeners = MagicMock()
    await _process(coordinator, _time(1000))
    await coordinator.async_set_value(DEVICE_TIME_REGISTER, 2000)
    await asyncio.sleep(0)
    assert coordinator.clock_write_pending
    assert coordinator.data[DEVICE_TIME_REGISTER] == 1000
    timers[0](None)
    assert not coordinator.clock_write_pending
    coordinator.async_update_listeners.assert_called_once()
    assert not coordinator.clock_advanced
    assert len(coordinator.ws.sent) == 1


async def test_new_reading_becomes_fallback_for_next_write(coordinator, timers):
    coordinator.data[2387] = 53
    await coordinator.async_set_value(2387, 50)
    await _process(coordinator, [{"registerIndex": 2387, "displayValue": 65}])
    await coordinator.async_set_value(2387, 55)
    await asyncio.sleep(0)
    timers[-1](None)
    await asyncio.sleep(0)
    assert coordinator.data[2387] == 65
    assert len(coordinator.ws.sent) == 2
