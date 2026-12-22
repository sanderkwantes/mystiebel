"""Tests for device-offline detection and write confirmation in the coordinator.

The cloud keeps serving the last known values when the device loses its
connection, and silently drops writes the device does not fetch within 20 s.
"""

import asyncio
import logging
from datetime import timedelta
from asyncio import Lock

import pytest

from custom_components.mystiebel import coordinator as coord_mod
from custom_components.mystiebel.coordinator import (
    DEVICE_OFFLINE_AFTER,
    DEVICE_TIME_REGISTER,
    MyStiebelCoordinator,
)
from homeassistant.util import dt as dt_util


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
        lambda hass, delay, action: scheduled.append(action),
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
    c._clock_seen = False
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
