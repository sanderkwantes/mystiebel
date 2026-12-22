"""Regression tests for shared sensor and hygiene time device information.

Since Home Assistant 2026.11, DeviceInfo is a dataclass. Setting its fields by
key, as in device_info["sw_version"] = ..., still works but logs a deprecation
warning that says it stops working in 2027.12. Before 2026.11, DeviceInfo is a
TypedDict. These tests build the entity against the installed Home Assistant
version and check the device info it describes, and that building it does not
use the deprecated dict-style access.
"""

import logging

import pytest
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC

from custom_components.mystiebel.const import DOMAIN
from custom_components.mystiebel.sensor import MyStiebelSensor
from custom_components.mystiebel.time import MyStiebelHygieneTimeEntity


class FakeCoordinator:
    def __init__(self, sw_version, mac_address):
        self.installation_id = "test-install"
        self.device_name = "Test device"
        self.model = "Test model"
        self.sw_version = sw_version
        self.mac_address = mac_address
        self.data = {}
        self.last_update_success = True
        self.device_online = True


def _set_fields(device_info):
    """Return the set fields of a DeviceInfo dataclass or TypedDict."""
    if hasattr(device_info, "as_dict"):
        return device_info.as_dict()
    return dict(device_info)


BASE_FIELDS = {
    "identifiers": {(DOMAIN, "test-install")},
    "name": "Test device",
    "manufacturer": "Stiebel Eltron",
    "model": "Test model",
}


@pytest.mark.parametrize(
    ("sw_version", "mac_address", "expected"),
    [
        (
            "1.2.3",
            "aa:bb:cc:dd:ee:ff",
            {
                **BASE_FIELDS,
                "sw_version": "1.2.3",
                "connections": {(CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:ff")},
            },
        ),
        ("1.2.3", None, {**BASE_FIELDS, "sw_version": "1.2.3"}),
        (
            None,
            "aa:bb:cc:dd:ee:ff",
            {
                **BASE_FIELDS,
                "connections": {(CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:ff")},
            },
        ),
        ("", "", BASE_FIELDS),
        (None, None, BASE_FIELDS),
    ],
)
def test_shared_device_info(caplog, sw_version, mac_address, expected):
    coordinator = FakeCoordinator(sw_version, mac_address)
    with caplog.at_level(logging.WARNING):
        sensor = MyStiebelSensor(coordinator, 15, {})
        hygiene = MyStiebelHygieneTimeEntity(coordinator)
        assert _set_fields(sensor.device_info) == expected
        assert _set_fields(hygiene.device_info) == expected
    assert "deprecated as device infos are dataclasses" not in caplog.text


def test_hygiene_availability_requires_online_device_and_both_registers():
    coordinator = FakeCoordinator(None, None)
    hygiene = MyStiebelHygieneTimeEntity(coordinator)
    coordinator.data = {2483: 0}
    assert not hygiene.available
    coordinator.data[2477] = 0
    assert hygiene.available
    coordinator.device_online = False
    assert not hygiene.available
    coordinator.device_online = True
    coordinator.last_update_success = False
    assert not hygiene.available
    coordinator.last_update_success = True
    del coordinator.data[2483]
    assert not hygiene.available
