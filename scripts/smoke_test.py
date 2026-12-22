"""Exercise the local MyStiebel integration with disposable Home Assistant data."""

import asyncio
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant import bootstrap, config_entries, runner
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er


async def check_hot_water_plus(hass, coordinator, entries):
    """Drive real HA services using an in-memory WebSocket only."""
    socket = MagicMock(closed=False)
    socket.send_json = AsyncMock()
    coordinator.set_websocket(socket)
    clock = 1711479480
    coordinator.async_set_updated_data({2391: clock, 2394: 0, 2487: 0, 2488: 0})
    entities = {e.unique_id: e.entity_id for e in entries}
    end = entities["mystiebel_1_hot_water_plus_end"]
    switch = entities["mystiebel_1_2487_switch"]
    deadline = coordinator.device_time_observed + timedelta(hours=4)
    await hass.services.async_call(
        "datetime",
        "set_value",
        {"entity_id": end, "datetime": deadline.isoformat()},
        blocking=True,
    )
    socket.send_json.assert_not_awaited()
    assert hass.states.get(end).state == deadline.isoformat()
    for service, flag in [("turn_on", 1), ("turn_off", 0)]:
        await hass.services.async_call(
            "switch", service, {"entity_id": switch}, blocking=True
        )
        await hass.async_block_till_done()
        message = socket.send_json.call_args.args[0]
        assert message["method"] == "setValues"
        fields = message["params"]["fields"]
        assert fields == [
            {"registerIndex": 2394, "displayValue": (clock + 14400) * flag},
            {"registerIndex": 2487, "displayValue": flag},
        ]
        coordinator.process_data_update(fields)
        await hass.async_block_till_done()
        assert not coordinator._pending_writes
    assert hass.states.get(end).state == "unknown"
    print("PASS simulated Hot Water Plus services")


async def check_device_clock(hass, coordinator, entries):
    """Press a simulated WWK button and confirm the clock stays read-only until echoed."""
    from homeassistant.util import dt as dt_util

    from custom_components.mystiebel.device_clock import local_minutes

    socket = MagicMock(closed=False)
    socket.send_json = AsyncMock()
    coordinator.set_websocket(socket)
    entities = {e.unique_id: e.entity_id for e in entries}
    now = local_minutes(dt_util.utcnow()) * 60
    for value in (now - 660, now - 600):
        coordinator.process_data_update(
            [{"registerIndex": 2391, "displayValue": value}]
        )
        await hass.async_block_till_done()
    socket.send_json.assert_not_awaited()
    drift = entities["mystiebel_1_clock_drift"]
    assert hass.states.get(drift).state == "-10"
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": entities["mystiebel_1_sync_clock"]},
        blocking=True,
    )
    socket.send_json.assert_awaited_once()
    fields = socket.send_json.call_args.args[0]["params"]["fields"]
    assert fields == [{"registerIndex": 2391, "displayValue": now}]
    assert coordinator.data[2391] == now - 600
    coordinator.process_data_update(fields)
    await hass.async_block_till_done()
    assert hass.states.get(drift).state == "0"
    assert not coordinator.clock_write_pending
    print("PASS simulated clock sync")


async def check_ventilation(hass, entry, entries, flow):
    """Exercise ventilation options and the select service with a fake cloud."""
    from custom_components.mystiebel.const import DOMAIN
    from custom_components.mystiebel.ventilation import ENABLE_VENTILATION

    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert flow["type"] == FlowResultType.FORM
    assert flow["data_schema"]({}) == {ENABLE_VENTILATION: False}
    assert coordinator.ventilation is None
    assert len(entries) == 12
    assert {e.domain for e in entries} == {"sensor", "binary_sensor"}
    assert all(p["access"] == ["read"] for p in coordinator.parameters.values())
    assert 2391 not in coordinator.active_fields
    coordinator._device_time_changed -= timedelta(minutes=11)
    coordinator.process_data_update(
        [
            {"registerIndex": 2555, "displayValue": "1.0000"},
            {"registerIndex": 2564, "displayValue": "1.0000"},
            {"registerIndex": 2565, "displayValue": "4.0000"},
        ]
    )
    await hass.async_block_till_done()
    assert coordinator.device_online
    entities = {e.unique_id: e.entity_id for e in entries}
    assert hass.states.get(entities["mystiebel_3_2555"]).state == "on"
    assert float(hass.states.get(entities["mystiebel_3_2564"]).state) == 1
    assert hass.states.get(entities["mystiebel_3_2565"]).state == "Time program"
    print("PASS read-only LWZx80 options, availability and ventilation readings")

    await hass.config_entries.options.async_configure(
        flow["flow_id"], user_input={ENABLE_VENTILATION: True}
    )
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    request = coordinator.websocket_client.async_request
    request.assert_not_awaited()
    request.return_value = [{"registerIndex": 2565}]
    coordinator.async_set_updated_data({2565: 4, 2564: 1})
    registry = er.async_get(hass)
    select = registry.async_get_entity_id("select", DOMAIN, "mystiebel_3_2565_select")
    assert hass.states.get(select).state == "Time program"
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "Level 2"}, blocking=True
    )
    request.assert_awaited_once()
    assert request.call_args.args[0]["params"]["fields"] == [
        {"registerIndex": 2565, "displayValue": 2}
    ]
    assert hass.states.get(select).state == "Time program"
    coordinator.process_data_update([{"registerIndex": 2565, "displayValue": 2}])
    await hass.async_block_till_done()
    assert hass.states.get(select).state == "Level 2"
    assert hass.states.get(entities["mystiebel_3_2565"]).state == "Level 2"
    assert float(hass.states.get(entities["mystiebel_3_2564"]).state) == 1
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["data_schema"]({}) == {ENABLE_VENTILATION: True}
    await hass.config_entries.options.async_configure(
        flow["flow_id"], user_input={ENABLE_VENTILATION: False}
    )
    await hass.async_block_till_done()
    assert coordinator.ventilation.blocked
    assert hass.data[DOMAIN][entry.entry_id].ventilation is None
    assert hass.states.get(select) is None or hass.states.get(select).state == "unavailable"
    print("PASS LWZx80 opt-in, mode selection, independent sensor and opt-out")


async def main(path):
    root = Path(__file__).resolve().parents[1]
    (path / "custom_components").symlink_to(root / "custom_components")
    (path / "configuration.yaml").write_text(
        """http:
  server_host: 127.0.0.1
  server_port: 18124
homeassistant:
  name: Test
  time_zone: Europe/Amsterdam
  country: NL
  unit_system: metric
  latitude: 52
  longitude: 5
  elevation: 3
"""
    )
    hass = await bootstrap.async_setup_hass(
        runner.RuntimeConfig(config_dir=str(path), skip_pip=True)
    )
    if hass is None:
        raise RuntimeError("Home Assistant setup failed")
    try:
        if hass.config.safe_mode or hass.config.recovery_mode:
            raise RuntimeError(
                "Home Assistant entered safe or recovery mode. Check dependencies and port 18124."
            )
        await hass.async_start()
        await check_installations(hass)
    finally:
        await hass.async_stop()


async def check_installations(hass):
    from custom_components import mystiebel as m

    root = Path(__file__).resolve().parents[1]
    assert Path(m.__file__).resolve().parent == root / "custom_components" / "mystiebel"

    items = [
        {"id": str(n), "profile": {"name": model}, "location": {"city": "Test"}}
        for n, model in enumerate(["WWK-I", "WWK-I", "LWZx80"], 1)
    ]
    with (
        patch.object(
            m, "_fetch_installations", AsyncMock(return_value={"items": items})
        ),
        patch.object(m, "setup_websocket_listener", return_value=AsyncMock()),
    ):
        for item in items:
            entry = config_entries.ConfigEntry(
                domain="mystiebel",
                title=item["profile"]["name"],
                unique_id=item["id"],
                version=1,
                minor_version=1,
                options={},
                data={
                    "installation_id": item["id"],
                    "username": "dummy",
                    "password": "dummy",
                    "client_id": "test",
                },
                source="user",
                discovery_keys=MappingProxyType({}),
                subentries_data=[],
            )
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done()
            entries = er.async_entries_for_config_entry(
                er.async_get(hass), entry.entry_id
            )
            assert entry.state == config_entries.ConfigEntryState.LOADED
            assert set(entry.data) == {"installation_id", "credential_id"}
            flow = await hass.config_entries.options.async_init(entry.entry_id)
            if item["profile"]["name"] == "LWZx80":
                await check_ventilation(hass, entry, entries, flow)
                continue
            assert len(entries) == 204
            assert flow["type"] == FlowResultType.FORM
            defaults = flow["data_schema"]({})
            assert defaults["auto_sync_clock"] is False
            if item["id"] == "2":
                await check_opt_in(hass, entry, flow, defaults)
                continue
            hass.config_entries.options.async_abort(flow["flow_id"])
            await check_device_clock(hass, hass.data[m.DOMAIN][entry.entry_id], entries)
            await check_hot_water_plus(
                hass, hass.data[m.DOMAIN][entry.entry_id], entries
            )
            await check_migration(hass, entry, entries)


async def check_opt_in(hass, entry, flow, defaults):
    from custom_components.mystiebel.const import DOMAIN

    # Only this simulated entry opts in. Capture the scheduled callback.
    with patch(
        "custom_components.mystiebel.device_clock.async_track_time_change"
    ) as track:
        track.return_value.return_value = None
        await hass.config_entries.options.async_configure(
            flow["flow_id"],
            user_input={**defaults, "auto_sync_clock": True},
        )
        await hass.async_block_till_done()
        assert entry.options["auto_sync_clock"] is True
        track.assert_called_once()
        assert track.call_args.kwargs == {"hour": 4, "minute": 15, "second": 0}
        coordinator = hass.data[DOMAIN][entry.entry_id]
        socket = MagicMock(closed=False)
        socket.send_json = AsyncMock()
        coordinator.set_websocket(socket)
        for tick in (1711479480, 1711479540):
            coordinator.process_data_update(
                [
                    {"registerIndex": 2391, "displayValue": tick},
                    {"registerIndex": 2487, "displayValue": 0},
                    {"registerIndex": 2488, "displayValue": 0},
                ]
            )
            await hass.async_block_till_done()
        socket.send_json.assert_not_awaited()
        await track.call_args.args[1](coordinator.device_time_observed)
        socket.send_json.assert_awaited_once()
        fields = socket.send_json.call_args.args[0]["params"]["fields"]
        assert [f["registerIndex"] for f in fields] == [2391]
        coordinator.process_data_update(fields)
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(entry.entry_id)
        track.return_value.assert_called_once()
        print("PASS simulated opt-in schedule and unload")


async def check_migration(hass, entry, entries):
    registry = er.async_get(hass)
    entity = next(e for e in entries if e.unique_id == "mystiebel_1_15")
    await hass.config_entries.async_unload(entry.entry_id)
    clock = next(e for e in entries if e.unique_id == "mystiebel_1_2391")
    registry.async_update_entity(
        clock.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION
    )
    registry.async_update_entity(entity.entity_id, new_unique_id="mystiebel_15")
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state == config_entries.ConfigEntryState.LOADED
    await hass.async_block_till_done()
    assert registry.async_get(entity.entity_id).unique_id == "mystiebel_1_15"
    assert registry.async_get(clock.entity_id).disabled_by is None
    print("PASS entity migration and reload")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run the smoke test with Python assertions enabled.")
    with TemporaryDirectory() as d:
        asyncio.run(main(Path(d)), loop_factory=runner.create_event_loop)
