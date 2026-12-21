"""Hot Water Plus switch and datetime behavior with an in-memory WebSocket."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from custom_components.mystiebel.coordinator import MyStiebelCoordinator
from custom_components.mystiebel.datetime import HotWaterPlusEnd
from custom_components.mystiebel.parameters import load_parameters
from custom_components.mystiebel.sensor import MyStiebelSensor
from custom_components.mystiebel.switch import MyStiebelSwitch


class FakeWebSocket:
    closed = False

    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


@pytest.fixture
def clock(monkeypatch):
    now = [datetime(2026, 12, 22, 0, 0, tzinfo=UTC)]
    monkeypatch.setattr(dt_util, "utcnow", lambda: now[0])
    return now


@pytest.fixture
async def coordinator(clock):
    with patch.object(DataUpdateCoordinator, "__init__", return_value=None):
        device = MyStiebelCoordinator(
            MagicMock(), None, "test", "1", "client", "Test", "WWK", None, None, 180, 12
        )
    device.hass = MagicMock()
    device.set_websocket(FakeWebSocket())
    device.async_set_updated_data = MagicMock()
    device.async_update_listeners = MagicMock()
    device.data = {2394: "0.0000", 2487: "0.0000"}
    await _tick(device, "1711479480.0000")
    return device


@pytest.fixture
def plus(coordinator):
    return MyStiebelSwitch(coordinator, 2487, {}), HotWaterPlusEnd(coordinator)


async def _tick(coordinator, value):
    coordinator.process_data_update([{"registerIndex": 2391, "displayValue": value}])
    await asyncio.sleep(0)


def test_hot_water_plus_sensor_hides_epoch(coordinator):
    param = load_parameters("en")["parameters"][2394]
    end = MyStiebelSensor(coordinator, 2394, param)
    assert end.native_value is None
    coordinator.data[2394] = 1800000000
    assert end.native_value.timestamp() == 1800000000


def _fields(coordinator):
    message = coordinator.ws.sent[-1]
    assert message["method"] == "setValues"
    return {f["registerIndex"]: f["displayValue"] for f in message["params"]["fields"]}


async def test_default_duration_and_clear_without_clock(coordinator, plus, clock):
    switch, end = plus
    await switch.async_turn_on()
    await asyncio.sleep(0)
    assert _fields(coordinator) == {2394: 1711738680, 2487: 1}
    assert end.native_value == clock[0].replace(second=0, microsecond=0) + timedelta(
        hours=72
    )
    await switch.async_turn_on()
    assert len(coordinator.ws.sent) == 1
    coordinator.data.pop(2391)
    await switch.async_turn_off()
    await asyncio.sleep(0)
    assert _fields(coordinator) == {2394: 0, 2487: 0}
    assert end.native_value is None


@pytest.mark.parametrize(
    "invalid", [None, "0.0000", -1, "bad", "inf", "nan", 1451602800, 1e30]
)
async def test_invalid_clock_blocks_activation(coordinator, plus, invalid):
    switch, _ = plus
    coordinator.data[2391] = invalid
    with pytest.raises(ServiceValidationError):
        await switch.async_turn_on()
    assert not coordinator.ws.sent


async def test_stopped_clock_blocks_activation(coordinator, plus, clock):
    clock[0] += timedelta(minutes=10)
    with pytest.raises(ServiceValidationError):
        await plus[0].async_turn_on()
    assert not coordinator.ws.sent


async def test_local_deadline_across_dst_and_active_edit(coordinator, plus, clock):
    switch, end = plus
    clock[0] = datetime(2026, 3, 29, 0, 30, tzinfo=UTC)
    coordinator._device_time_changed = clock[0]
    target = datetime(2026, 3, 29, 3, 30, tzinfo=ZoneInfo("Europe/Amsterdam"))
    await end.async_set_value(target)
    assert end.native_value == target
    assert not coordinator.ws.sent
    clock[0] += timedelta(minutes=2)
    await _tick(coordinator, 1711479600)
    await switch.async_turn_on()
    await asyncio.sleep(0)
    assert _fields(coordinator) == {2394: 1711479480 + 3600, 2487: 1}
    assert coordinator.planned_hot_water_end is None
    assert end.native_value == target
    await end.async_set_value(target + timedelta(hours=1))
    await asyncio.sleep(0)
    assert _fields(coordinator) == {2394: 1711479480 + 7200}
    assert end.native_value == target + timedelta(hours=1)


async def test_expired_choice_does_not_activate(coordinator, plus, clock):
    switch, end = plus
    with pytest.raises(ServiceValidationError):
        await end.async_set_value(clock[0] - timedelta(hours=1))
    await end.async_set_value(clock[0] + timedelta(minutes=1))
    clock[0] += timedelta(minutes=2)
    with pytest.raises(ServiceValidationError):
        await switch.async_turn_on()
    assert not coordinator.ws.sent


async def test_send_failure_retains_planned_end(coordinator, plus, clock):
    switch, end = plus
    await end.async_set_value(clock[0] + timedelta(hours=2))
    coordinator.ws.closed = True
    with pytest.raises(HomeAssistantError):
        await switch.async_turn_on()
    assert end.native_value is not None
    assert not coordinator.ws.sent


async def test_display_does_not_drift_between_clock_updates(coordinator, plus, clock):
    switch, end = plus
    await switch.async_turn_on()
    await asyncio.sleep(0)
    original = end.native_value
    clock[0] += timedelta(minutes=1)
    assert end.native_value == original
    await _tick(coordinator, 1711479540)
    assert end.native_value == original


async def test_request_with_unset_end_can_be_repaired(coordinator, plus):
    switch, end = plus
    coordinator.data[2487] = "1.0000"
    assert end.native_value is None
    await switch.async_turn_on()
    await asyncio.sleep(0)
    assert _fields(coordinator) == {2394: 1711738680, 2487: 1}


async def test_live_edit_example_uses_only_end_register(coordinator, plus, clock):
    switch, end = plus
    coordinator._device_time_changed = datetime(2026, 12, 21, 23, 0, tzinfo=UTC)
    clock[0] = coordinator._device_time_changed
    coordinator.data.update(
        {2391: 1797897600, 2394: 1798156800, 2487: 1, 2488: 1, 2758: 8}
    )
    selected = datetime(2026, 12, 23, 14, 30, tzinfo=ZoneInfo("Europe/Amsterdam"))
    await end.async_set_value(selected)
    assert len(coordinator.ws.sent) == 1
    assert coordinator.ws.sent[0]["params"]["fields"] == [
        {"registerIndex": 2394, "displayValue": 1798036200}
    ]
    await asyncio.sleep(0)
    assert switch.is_on
    assert end.native_value == selected


async def test_unrelated_switch_still_sends_one_field(coordinator):
    await MyStiebelSwitch(coordinator, 2384, {}).async_turn_on()
    assert _fields(coordinator) == {2384: 1}
    await asyncio.sleep(0)
