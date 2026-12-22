"""Simulate ventilation RPC acknowledgements, delayed readings and errors."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.mystiebel import ventilation as vent
from custom_components.mystiebel.coordinator import MyStiebelCoordinator
from custom_components.mystiebel.websocket_client import WebSocketClient


@pytest.fixture
def unit(monkeypatch):
    coordinator = SimpleNamespace(
        model="LWZx80",
        installation_id="test",
        client_id="dummy",
        hass=None,
        ws=SimpleNamespace(closed=False, send_json=AsyncMock()),
        process_data_update=Mock(),
        async_update_listeners=Mock(),
    )
    client = WebSocketClient(None, None, coordinator, None, [2564, 2565])
    coordinator.websocket_client = client
    coordinator.ventilation = vent.VentilationControl(coordinator)
    coordinator.timer = Mock(return_value=Mock())
    monkeypatch.setattr(vent, "async_call_later", coordinator.timer)
    coordinator.clock = Mock(return_value=100)
    monkeypatch.setattr(vent, "monotonic", coordinator.clock)
    return coordinator


async def reply(unit, message, **payload):
    await unit.websocket_client._handle_text_message(
        unit.ws, json.dumps({"id": message["id"], **payload})
    )


@pytest.mark.parametrize("mode", range(5))
async def test_mode_round_trip(unit, mode):
    async def cloud(message):
        if message["method"] == "setValues":
            assert message["params"]["fields"] == [
                {"registerIndex": 2565, "displayValue": mode}
            ]
            await reply(unit, {"id": 0}, result=False)
            await reply(unit, message, result=[{"registerIndex": 2565}])
        else:
            assert message["method"] == "getValues"
            assert message["params"]["fields"] == [2565]
            await reply(
                unit,
                message,
                result={
                    "fields": [{"registerIndex": 2565, "displayValue": f"{mode}.0000"}]
                },
            )

    unit.ws.send_json.side_effect = cloud
    await unit.ventilation.async_set_mode(mode)
    unit.process_data_update.assert_not_called()
    _, delay, verify = unit.timer.call_args.args
    assert delay == 40
    await verify(None)
    unit.process_data_update.assert_called_once_with(
        [{"registerIndex": 2565, "displayValue": f"{mode}.0000"}]
    )
    assert not unit.ventilation.blocked
    assert not unit.websocket_client._requests


@pytest.mark.parametrize("mode", [-1, 5, True, 1.0, "2", None])
async def test_invalid_mode_and_generic_writes_rejected(unit, mode):
    with pytest.raises(HomeAssistantError):
        await unit.ventilation.async_set_mode(mode)
    assert not await MyStiebelCoordinator.async_set_values(unit, {2564: 2, 2565: 1})
    unit.ws.send_json.assert_not_awaited()


@pytest.mark.parametrize(
    "payload",
    [
        {"error": {"code": -32802}},
        {"result": [{"registerIndex": 2565, "errorCode": -32802}]},
        {"result": [{"registerIndex": 2564}]},
        {"result": []},
        {"result": True},
    ],
)
async def test_failed_write_blocks_until_reload(unit, payload):
    async def cloud(message):
        await reply(unit, message, **payload)

    unit.ws.send_json.side_effect = cloud
    for _ in range(2):
        with pytest.raises(HomeAssistantError, match="blocked"):
            await unit.ventilation.async_set_mode(1)
        unit.clock.return_value += 11
    unit.ws.send_json.assert_awaited_once()
    unit.timer.assert_not_called()


async def test_cooldown_and_unload(unit):
    unit.websocket_client.async_request = AsyncMock(
        return_value=[{"registerIndex": 2565}]
    )
    await unit.ventilation.async_set_mode(1)
    unit.clock.return_value += 9.99
    with pytest.raises(HomeAssistantError, match="10 seconds"):
        await unit.ventilation.async_set_mode(2)
    unit.clock.return_value = 110
    await unit.ventilation.async_set_mode(2)
    unit.timer.return_value.assert_called_once()
    unit.ventilation.close()
    assert unit.timer.return_value.call_count == 2
    assert unit.websocket_client.async_request.await_count == 2


@pytest.mark.parametrize(
    "reading",
    [
        {"fields": [{"registerIndex": 2565, "displayValue": 4}]},
        {"fields": []},
        TimeoutError(),
    ],
)
async def test_unconfirmed_mode_locks_without_retry(unit, reading):
    unit.websocket_client.async_request = AsyncMock(
        side_effect=[[{"registerIndex": 2565}], reading]
    )
    await unit.ventilation.async_set_mode(3)
    await unit.timer.call_args.args[2](None)
    assert unit.ventilation.blocked
    assert unit.websocket_client.async_request.await_count == 2


async def test_in_flight_guard_and_transport_failure(unit):
    started = asyncio.Event()
    release = asyncio.Event()

    async def fail(message):
        started.set()
        await release.wait()
        raise ConnectionError

    unit.ws.send_json.side_effect = fail
    first = asyncio.create_task(unit.ventilation.async_set_mode(1))
    await started.wait()
    unit.clock.return_value += 11
    with pytest.raises(HomeAssistantError):
        await unit.ventilation.async_set_mode(2)
    release.set()
    with pytest.raises(HomeAssistantError):
        await first
    assert unit.ventilation.blocked
    assert not unit.websocket_client._requests
    unit.ws.send_json.assert_awaited_once()
