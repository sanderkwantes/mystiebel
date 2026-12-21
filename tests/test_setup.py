"""Multi-installation regression tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.mystiebel import _migrate_unique_ids, er
from custom_components.mystiebel.config_flow import MyStiebelConfigFlow


async def test_duplicate_device_labels():
    flow = MyStiebelConfigFlow()
    flow.hass = MagicMock()
    items = [
        {"id": i, "profile": {"name": "WWK"}, "location": {"city": "Utrecht"}}
        for i in (101, 102)
    ]
    auth = AsyncMock()
    auth.get_installations.return_value = {"items": items}
    with (
        patch(
            "custom_components.mystiebel.config_flow.MyStiebelAuth", return_value=auth
        ),
        patch(
            "custom_components.mystiebel.config_flow.aiohttp_client.async_get_clientsession"
        ),
        patch.object(flow, "async_step_device", new_callable=AsyncMock) as step,
    ):
        await flow.async_step_user({"username": "test", "password": "test"})
        step.assert_awaited_once()
    assert list(flow.installations.values()) == items


async def test_registry_migration_is_idempotent():
    entry = SimpleNamespace(entry_id="entry", data={"installation_id": 101})
    registry = MagicMock()
    registry.async_get_entity_id.return_value = None
    entries = [
        SimpleNamespace(
            id=i,
            platform="mystiebel",
            domain="time",
            entity_id=f"time.t{i}",
            unique_id=f"mystiebel_{suffix}",
        )
        for i, suffix in enumerate(
            [
                "15",
                "13_number",
                "20_start",
                "20_end",
                "2487_switch",
                "2466_select",
                "hygiene_start_time",
                "101_available_baths",
            ]
        )
    ]
    lookup = registry.entities.get_entries_for_config_entry_id
    lookup.return_value = entries

    def update(entity_id, new_unique_id):
        entity = next(e for e in entries if e.entity_id == entity_id)
        entity.unique_id = new_unique_id

    registry.async_update_entity.side_effect = update
    with patch.object(er, "async_get", return_value=registry):
        for _ in range(2):
            await _migrate_unique_ids(MagicMock(), entry)
    lookup.assert_called_with("entry")
    assert registry.async_update_entity.call_count == 7
    assert all(e.unique_id.startswith("mystiebel_101_") for e in entries)


async def test_migration_skips_existing_target():
    entry = SimpleNamespace(entry_id="entry", data={"installation_id": 101})
    registry = MagicMock()
    entity = SimpleNamespace(
        id="legacy",
        platform="mystiebel",
        domain="sensor",
        entity_id="sensor.my_temperature",
        unique_id="mystiebel_15",
    )
    registry.entities.get_entries_for_config_entry_id.return_value = [entity]
    registry.async_get_entity_id.return_value = "sensor.existing_temperature"
    with patch.object(er, "async_get", return_value=registry):
        await _migrate_unique_ids(MagicMock(), entry)
    registry.async_get_entity_id.assert_called_once_with(
        "sensor", "mystiebel", "mystiebel_101_15"
    )
    registry.async_update_entity.assert_not_called()
