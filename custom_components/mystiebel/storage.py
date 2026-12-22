"""Private, atomic Home Assistant storage for MyStiebel credentials."""

import asyncio
import os
import stat
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}_credentials"
_LOCK_KEY = f"{STORAGE_KEY}_lock"


def _restrict_permissions(path: str) -> None:
    """Restrict an existing legacy file without rewriting its contents."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            raise HomeAssistantError("Invalid MyStiebel credential storage file")
        if mode & 0o077:
            os.fchmod(fd, mode & 0o600)
    finally:
        os.close(fd)


class CredentialStore:
    """Keep all installations in one versioned Home Assistant store."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store = Store(
            hass, STORAGE_VERSION, STORAGE_KEY, private=True, atomic_writes=True
        )
        # Setup, migration and removal can run concurrently for different entries.
        self._lock = hass.data.setdefault(_LOCK_KEY, asyncio.Lock())

    async def _read(self) -> dict[str, Any]:
        """Read the latest snapshot while holding the shared lock."""
        if os.name == "posix":
            await self.hass.async_add_executor_job(
                _restrict_permissions, self._store.path
            )
        data = await self._store.async_load()
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise HomeAssistantError("Invalid MyStiebel credential storage format")
        return data

    async def _write(self, data: dict[str, Any]) -> None:
        """Verify persistence before the caller can discard legacy credentials."""
        await self._store.async_save(data)
        # Store can log a write failure without propagating it to the caller.
        if await self._store.async_load() != data:
            raise HomeAssistantError("Could not verify MyStiebel credential storage")

    async def async_save(
        self,
        entry_id: str,
        username: str,
        password: str,
        client_id: str,
        token: str | None = None,
    ) -> None:
        """Save credentials without replacing another installation's updates."""
        async with self._lock:
            data = await self._read()
            data[entry_id] = {
                "username": username,
                "password": password,
                "client_id": client_id,
                "token": token,
                "last_updated": dt_util.now().isoformat(),
            }
            await self._write(data)

    async def async_get(self, entry_id: str) -> dict[str, Any] | None:
        """Get credentials for a specific entry."""
        async with self._lock:
            return (await self._read()).get(entry_id)

    async def async_remove(self, entry_id: str) -> None:
        """Remove only the credentials for the deleted entry."""
        async with self._lock:
            data = await self._read()
            if entry_id in data:
                del data[entry_id]
                await self._write(data)

    async def async_update_token(self, entry_id: str, token: str) -> None:
        """Update a token without recreating a removed entry."""
        async with self._lock:
            data = await self._read()
            if entry_id in data:
                data[entry_id]["token"] = token
                data[entry_id]["last_updated"] = dt_util.now().isoformat()
                await self._write(data)
