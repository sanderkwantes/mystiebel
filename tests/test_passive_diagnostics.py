"""Simulate WebSocket traffic and inspect the JSON a user would share."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.mystiebel import diagnostics as diag
from custom_components.mystiebel.observations import (
    MAX_UNEXPECTED,
    RegisterObservations,
)
from custom_components.mystiebel.websocket_client import WebSocketClient


def field(index, value):
    return {"registerIndex": index, "displayValue": value}


@pytest.fixture
def setup_entry(monkeypatch):
    hass = SimpleNamespace(data={"mystiebel": {}})
    registry = {}
    monkeypatch.setattr(
        diag,
        "async_get_loaded_integration",
        lambda *_: SimpleNamespace(version="1.2.1"),
    )
    monkeypatch.setattr(diag.er, "async_get", lambda _: registry)
    monkeypatch.setattr(
        diag.er, "async_entries_for_config_entry", lambda reg, key: reg[key]
    )

    def setup(key, model="WWK-I 200 Plus"):
        entry = SimpleNamespace(
            entry_id=key,
            title="Private device",
            data={"username": "private@example.org", "token": "supersecret"},
        )
        registry[key] = [
            SimpleNamespace(domain="sensor", disabled=False, platform="mystiebel")
        ]
        c = SimpleNamespace(
            installation_id="9988776655",
            model=model,
            device_name="Private City",
            mac_address="02:03:04:05:06:07",
            ws=AsyncMock(),
            process_data_update=MagicMock(),
            data={
                65553: 123456,
                65556: "654321",
                2394: 1777777777,
                2487: 0,
                2488: "supersecret",
                65535: 1,
                65536: 0,
                65537: "00",
                65560: 80,
            },
            parameters={15: {"access": ["read"]}, 2487: {"access": ["read_write"]}},
        )
        c.ws.closed = False
        c.websocket_client = WebSocketClient(hass, None, c, None, [15, 2487])
        hass.data["mystiebel"][key] = c
        return hass, entry, c

    return setup


async def test_passive_snapshot_and_pushes(setup_entry):
    hass, entry, c = setup_entry("private-id")
    client = c.websocket_client
    await client._handle_values_response(
        c.ws,
        {"result": {"fields": [field(15, 0), field(2564, "1"), field(2487, None)]}},
    )
    assert c.ws.send_json.await_count == 1
    assert c.ws.send_json.await_args.args[0]["method"] == "Subscribe"
    await client._handle_value_update({"params": field(2564, 1.0)})
    await client._handle_value_update(
        {"params": {"fields": [field(2564, "3"), field(2564, 0)]}}
    )
    assert c.process_data_update.call_count == 3
    result = await diag.async_get_config_entry_diagnostics(hass, entry)
    report = result["issue_report"]
    registers = report["registers"]
    assert registers["counts"] == {
        "requested": 2,
        "received": 2,
        "missing": 1,
        "unknown": 1,
    }
    assert registers["missing"] == [
        2487
    ]  # Local cache alone is not a cloud observation.
    assert registers["received"] == [15, 2564]
    assert registers["writable_in_parameter_set"] == [2487]
    assert registers["unknown"]["2564"] == {
        "data_type": "integer",
        "changes_observed": 2,
        "minimum_observed": 0,
        "maximum_observed": 3,
    }
    assert report["firmware"] == {"controller": "1.0.00.0080", "wifi_adapter": None}
    assert report["integration_version"] == "1.2.1"
    assert result["hot_water_plus"] == {"2394": 1777777777, "2487": 0}
    assert "1777777777" not in json.dumps(report)
    assert c.ws.send_json.await_count == 1


async def test_privacy_and_entry_isolation(setup_entry):
    hass, first, c = setup_entry("private-id", "Private City 123456")
    _, second, other = setup_entry("other-id", "LWZx80")
    c.websocket_client.observations.observe(
        [
            field(65556, 42),
            field(65599, "987654"),
            field(4001, "private@example.org"),
            field(4002, "supersecret"),
            field(4003, 9988776655),
            field(4004, "02:03:04:05:06:07"),
            field(4005, float("nan")),
            field(4006, "inf"),
            field(4008, "52.123456"),
            field(4007, {"name": "Private device"}),
        ]
    )
    other.ws.closed = True
    result = await diag.async_get_config_entry_diagnostics(hass, first)
    serialized = json.dumps(result, allow_nan=False)
    for secret in (
        "Private",
        "private-id",
        "private@example.org",
        "supersecret",
        "02:03:04:05:06:07",
        "9988776655",
        "123456",
        "654321",
        "987654",
        "1777777777",
    ):
        assert secret not in serialized
    report = result["issue_report"]
    assert report["profile"]["status"] == "fallback"
    assert report["profile"]["parameter_set"] == "WWK"
    unknown = report["registers"]["unknown"]
    assert unknown["65556"] == unknown["65599"] == {"redacted": True}
    assert all("minimum_observed" not in stats for stats in unknown.values())
    result = await diag.async_get_config_entry_diagnostics(hass, second)
    assert "hot_water_plus" not in result
    assert result["issue_report"]["profile"]["status"] == "supported_read_only"
    assert not result["issue_report"]["websocket_connected"]
    assert result["issue_report"]["registers"]["unknown"] == {}
    from custom_components.mystiebel.ventilation import VentilationControl

    other.ventilation = VentilationControl(other)
    result = await diag.async_get_config_entry_diagnostics(hass, second)
    assert result["issue_report"]["profile"]["status"] == "beta_control_enabled"
    other.ventilation.close()
    result = await diag.async_get_config_entry_diagnostics(hass, second)
    assert result["issue_report"]["profile"]["status"] == "control_blocked"
    other.ws.send_json.assert_not_called()
    c.ws.send_json.assert_not_called()


async def test_unloaded_entry(setup_entry):
    hass, entry, _ = setup_entry("private-id")
    hass.data.clear()
    result = await diag.async_get_config_entry_diagnostics(hass, entry)
    assert result["issue_report"]["status"] == "not_loaded"


def test_bounded_tracking_and_missing_data():
    stats = RegisterObservations([15])
    stats.observe(
        [None, {}, field(-1, 1), field("private", 2), field(True, 1), field(15, None)]
    )
    assert stats.report()["received"] == []
    stats.observe([field(3000 + i, 1) for i in range(MAX_UNEXPECTED + 1)])
    stats.observe([field(15, 0), field(3000, "1.5"), field(3001, "secret")])
    result = stats.report()
    assert result["unknown_truncated"]
    assert len(result["unknown"]) == MAX_UNEXPECTED
    assert result["missing"] == []
    assert result["unknown"]["3000"]["maximum_observed"] == 1.5
    assert result["unknown"]["3001"] == {"data_type": "mixed", "changes_observed": 1}


async def test_fixed_point_snapshot_and_numeric_clock_update(setup_entry):
    hass, entry, c = setup_entry("private-id")
    water = {
        "2391": "1700000000.0000",
        "2394": "0.0000",
        "2486": "120.0000",
        "2487": "0.0000",
        "2488": "0.0000",
        "2751": "1.0000",
        "2758": "7.0000",
    }
    c.data.update({int(k): v for k, v in water.items()})
    c.data.update(
        {
            65535: "1.0000",
            65536: 0.0,
            65537: "00.0000",
            65560: "80.0000",
            65523: 2.0,
            65524: "1",
            65559: 3,
            65525: "0042.0000",
        }
    )
    for clock in ("1700000000.0000", 1700000060.0):
        c.data[2391] = clock
        result = await diag.async_get_config_entry_diagnostics(hass, entry)
        assert result["hot_water_plus"] == {**water, "2391": clock}
        report = result["issue_report"]
        assert report["firmware"] == {
            "controller": "1.0.00.0080",
            "wifi_adapter": "2.1.03.0042",
        }
        assert "1700000" not in json.dumps(report)
        assert "hot_water_plus" not in report
    c.ws.send_json.assert_not_called()


@pytest.mark.parametrize(
    "bad", [None, True, "1.0001", "1e2", "NaN", "inf", "private", "1.0x", "12345678901"]
)
def test_invalid_readings_are_not_coerced(bad):
    assert diag._firmware({1: 1, 2: 0, 3: 0, 4: bad}, (1, 2, 3, 4)) is None
    assert diag._hot_water_plus_values({"2394": bad, "65553": "1.0000"}) == {}


def test_firmware_requires_complete_bounded_integer_parts():
    assert diag._firmware({1: 1, 2: 0, 3: 0}, (1, 2, 3, 4)) is None
    for bad in ("-1.0000", "10000.0000", 1.5):
        assert diag._firmware({1: 1, 2: 0, 3: 0, 4: bad}, (1, 2, 3, 4)) is None
