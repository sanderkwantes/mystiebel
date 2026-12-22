"""Exercise Home Assistant storage with disposable files and dummy credentials."""

import asyncio
import json
import os
import stat
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import CoreState
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import storage as ha_storage

from custom_components import mystiebel
from custom_components.mystiebel.config_flow import MyStiebelConfigFlow
from custom_components.mystiebel.storage import STORAGE_KEY, CredentialStore


@pytest.fixture
async def hass(tmp_path):
    return SimpleNamespace(
        data={},
        loop=asyncio.get_running_loop(),
        state=CoreState.running,
        config=SimpleNamespace(
            config_dir=str(tmp_path), path=lambda *parts: str(tmp_path.joinpath(*parts))
        ),
        async_add_executor_job=asyncio.to_thread,
        config_entries=MagicMock(),
    )


async def test_private_atomic_round_trip(hass, tmp_path, caplog):
    path = tmp_path / ".storage" / STORAGE_KEY
    store = CredentialStore(hass)
    with patch.object(
        ha_storage, "write_utf8_file_atomic", wraps=ha_storage.write_utf8_file_atomic
    ) as write:
        await store.async_save(
            "entry-a", "dummy-user", "dummy-password", "dummy-client"
        )
        write.assert_called_once()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert (await CredentialStore(hass).async_get("entry-a"))[
        "password"
    ] == "dummy-password"
    assert json.loads(path.read_bytes())["version"] == 1
    assert "dummy-password" not in caplog.text


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
async def test_legacy_permissions_and_content(hass, tmp_path):
    path = tmp_path / ".storage" / STORAGE_KEY
    path.parent.mkdir()
    original = {
        "version": 1,
        "key": STORAGE_KEY,
        "data": {"legacy": {"username": "dummy-user"}},
    }
    path.write_text(json.dumps(original))
    path.chmod(0o644)
    assert await CredentialStore(hass).async_get("legacy") == original["data"]["legacy"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_bytes()) == original


async def test_concurrent_entries_and_removal(hass):
    first, second = CredentialStore(hass), CredentialStore(hass)
    await asyncio.gather(
        first.async_save("a", "A", "dummy-a", "id-a"),
        second.async_save("b", "B", "dummy-b", "id-b"),
    )
    assert (await second.async_get("a"))["password"] == "dummy-a"
    assert (await first.async_get("b"))["password"] == "dummy-b"
    await asyncio.gather(
        first.async_update_token("a", "dummy-token"),
        mystiebel.async_remove_entry(
            hass, SimpleNamespace(data={"credential_id": "b"})
        ),
    )
    await second.async_update_token("b", "discarded")
    assert await first.async_get("b") is None
    assert (await second.async_get("a"))["token"] == "dummy-token"


async def test_failed_load_never_replaces_existing_data(hass):
    store = CredentialStore(hass)
    await store.async_save("a", "A", "dummy-a", "id-a")
    with (
        patch.object(store._store, "async_load", side_effect=OSError),
        patch.object(store._store, "async_save") as save,
    ):
        with pytest.raises(OSError):
            await store.async_save("b", "B", "dummy-b", "id-b")
        save.assert_not_awaited()
    assert (await store.async_get("a"))["password"] == "dummy-a"


async def test_failed_write_preserves_legacy_entry(hass, caplog):
    entry = MagicMock()
    entry.data = {
        "installation_id": "1",
        "username": "dummy",
        "password": "dummy-password",
        "client_id": "test",
    }
    with (
        patch.object(mystiebel.aiohttp_client, "async_get_clientsession"),
        patch.object(
            ha_storage,
            "write_utf8_file_atomic",
            side_effect=ha_storage.WriteError("disk full"),
        ),
        pytest.raises(ConfigEntryNotReady),
    ):
        await mystiebel.async_setup_entry(hass, entry)
    hass.config_entries.async_update_entry.assert_not_called()
    assert "dummy-password" not in caplog.text


async def test_failed_new_entry_aborts_before_creation(hass):
    flow = MyStiebelConfigFlow()
    flow.hass = hass
    flow.user_credentials = {
        "username": "demo",
        "password": "dummy",
        "client_id": "test",
    }
    flow.installations = {"WWK": {"id": "1"}}
    with (
        patch.object(flow, "async_set_unique_id", AsyncMock()),
        patch.object(flow, "_abort_if_unique_id_configured"),
        patch.object(CredentialStore, "async_save", side_effect=HomeAssistantError),
        patch.object(flow, "async_abort") as abort,
        patch.object(flow, "async_create_entry") as create,
    ):
        await flow.async_step_device({"device": "WWK"})
    abort.assert_called_once_with(reason="credential_storage_failed")
    create.assert_not_called()


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
async def test_storage_symlink_does_not_change_target_permissions(hass, tmp_path):
    target = tmp_path / "other"
    target.write_text("unrelated")
    target.chmod(0o644)
    path = tmp_path / ".storage" / STORAGE_KEY
    path.parent.mkdir()
    path.symlink_to(target)
    with pytest.raises(OSError):
        await CredentialStore(hass).async_get("test")
    assert stat.S_IMODE(target.stat().st_mode) == 0o644


async def test_migration_persists_credentials_before_replacing_entry_data(hass):
    entry = MagicMock()
    entry.data = {
        "installation_id": "1",
        "username": "dummy",
        "password": "dummy-password",
        "client_id": "test",
    }
    with (
        patch.object(mystiebel.aiohttp_client, "async_get_clientsession"),
        patch.object(
            mystiebel, "_fetch_installations", side_effect=ConfigEntryNotReady
        ),
        pytest.raises(ConfigEntryNotReady),
    ):
        await mystiebel.async_setup_entry(hass, entry)
    updated = hass.config_entries.async_update_entry.call_args.kwargs["data"]
    assert set(updated) == {"installation_id", "credential_id"}
    assert updated["installation_id"] == "1"
    saved = await CredentialStore(hass).async_get(updated["credential_id"])
    assert saved["password"] == "dummy-password"
