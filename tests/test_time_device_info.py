"""Regression test for the hygiene time entity's device info.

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
        # Unknown values leave the fields unset rather than set to None
        (None, None, BASE_FIELDS),
    ],
)
def test_hygiene_time_device_info(caplog, sw_version, mac_address, expected):
    with caplog.at_level(logging.WARNING):
        entity = MyStiebelHygieneTimeEntity(FakeCoordinator(sw_version, mac_address))

    assert _set_fields(entity.device_info) == expected
    assert "deprecated as device infos are dataclasses" not in caplog.text
