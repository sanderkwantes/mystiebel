"""Integration for MyStiebel devices."""

import logging
import re
import uuid

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .coordinator import DEVICE_TIME_REGISTER, MyStiebelCoordinator
from .device_clock import setup_clock_sync
from .mystiebel_auth import MyStiebelAuth
from .parameters import load_profile
from .storage import CredentialStore
from .websocket_client import setup_websocket_listener

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["binary_sensor", "button", "datetime", "number", "select", "sensor", "switch", "time"]

SERVICE_RESTART_CONNECTION = "restart_connection"
SERVICE_RESTART_CONNECTION_SCHEMA = vol.Schema(
    {vol.Optional("config_entry_id"): str}
)


async def _async_restart_connection(hass: HomeAssistant, call: ServiceCall) -> None:
    """Restart the WebSocket client for one or all loaded entries."""
    entry_id = call.data.get("config_entry_id")
    coordinators = hass.data.get(DOMAIN, {})
    targets = [coordinators[entry_id]] if entry_id else list(coordinators.values())
    for coordinator in targets:
        websocket_client = getattr(coordinator, "websocket_client", None)
        if websocket_client is None:
            continue
        _LOGGER.info("Restarting WebSocket connection for %s", coordinator.installation_id)
        await websocket_client.restart()


async def _fetch_installations(auth: MyStiebelAuth) -> dict:
    """Let HA retry transient cloud failures during entry setup."""
    try:
        await auth.authenticate()
        return await auth.get_installations()
    except aiohttp.ClientResponseError as err:
        if err.status in (401, 403):
            raise ConfigEntryAuthFailed("MyStiebel denied access") from err
        if err.status in (408, 429) or 500 <= err.status < 600:
            raise ConfigEntryNotReady(f"MyStiebel returned HTTP {err.status}") from err
        raise
    except (
        aiohttp.ClientConnectionError,
        aiohttp.ClientPayloadError,
        TimeoutError,
    ) as err:
        raise ConfigEntryNotReady("Cannot reach MyStiebel") from err


async def _migrate_unique_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Scope legacy register IDs to their installation, retaining entity IDs."""
    registry = er.async_get(hass)
    installation_id = entry.data["installation_id"]

    def migrate(entity: er.RegistryEntry):
        # Respect user-disabled entities when exposing the previously hidden clock.
        clock_id = f"{DOMAIN}_{installation_id}_{DEVICE_TIME_REGISTER}"
        if (
            entity.platform == DOMAIN
            and entity.domain == "sensor"
            and entity.unique_id == clock_id
            and entity.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        ):
            return {"disabled_by": None}
        if entity.platform != DOMAIN or not re.fullmatch(
            r"mystiebel_(?:[0-9]+(?:_(?:switch|number|select|start|end))?|hygiene_start_time)",
            entity.unique_id,
        ):
            return None
        suffix = entity.unique_id.removeprefix("mystiebel_")
        unique_id = f"mystiebel_{installation_id}_{suffix}"
        if registry.async_get_entity_id(entity.domain, DOMAIN, unique_id):
            _LOGGER.warning("Skipping duplicate registry entry %s", entity.entity_id)
            return None
        updates = {"new_unique_id": unique_id}
        if (
            unique_id == clock_id
            and entity.domain == "sensor"
            and entity.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        ):
            updates["disabled_by"] = None
        return updates

    await er.async_migrate_entries(hass, entry.entry_id, migrate)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up MyStiebel from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    session = aiohttp_client.async_get_clientsession(hass)

    # Load credential store
    credential_store = CredentialStore(hass)
    await credential_store.async_load()

    # Check if this is an old entry with plain text credentials
    if "username" in entry.data:
        _LOGGER.info("Migrating plain text credentials to encrypted storage")

        # Save current credentials before removing them
        username = entry.data["username"]
        password = entry.data["password"]
        client_id = entry.data["client_id"]

        # Generate new credential ID
        credential_id = str(uuid.uuid4())

        # Save credentials to encrypted storage
        await credential_store.async_save(
            entry_id=credential_id,
            username=username,
            password=password,
            client_id=client_id,
        )

        # Update config entry to remove plain text credentials
        new_data = {
            "credential_id": credential_id,
            "installation_id": entry.data["installation_id"],
        }
        hass.config_entries.async_update_entry(entry, data=new_data)

        _LOGGER.info("Migration complete - credentials are now encrypted")
    else:
        # New entry or already migrated - get credentials from encrypted storage
        credential_id = entry.data.get("credential_id")
        if not credential_id:
            _LOGGER.error("No credential_id found in config entry")
            return False

        credentials = await credential_store.async_get(credential_id)
        if not credentials:
            _LOGGER.error("Credentials not found in encrypted storage for ID %s", credential_id)
            return False

        username = credentials["username"]
        password = credentials["password"]
        client_id = credentials["client_id"]

    installation_id = str(entry.data["installation_id"])

    auth = MyStiebelAuth(session, username, password, client_id)
    installations = await _fetch_installations(auth)
    token = auth.token
    device_data = next(
        (item for item in installations["items"] if str(item["id"]) == installation_id),
        None,
    )
    if not device_data:
        _LOGGER.error("Could not find installation with ID {installation_id}")
        return False

    device_name = f"{device_data.get('profile', {}).get('name', 'Unknown')} in {device_data.get('location', {}).get('city', 'Unknown')}"
    model = device_data.get("profile", {}).get("name", "Unknown")
    sw_version = device_data.get("firmware", {}).get("firmwareVersion")
    mac_address = device_data.get("macAddress")

    options = entry.options
    bath_volume = options.get("bath_volume", 180)
    shower_output = options.get("shower_output", 12)

    coordinator = MyStiebelCoordinator(
        hass,
        session,
        token,
        installation_id,
        client_id,
        device_name,
        model,
        sw_version,
        mac_address,
        bath_volume,
        shower_output,
    )
    entry.async_on_unload(coordinator.cancel_pending_writes)
    hass.data[DOMAIN][entry.entry_id] = coordinator

    language = hass.config.language
    loaded_data = await hass.async_add_executor_job(load_profile, language, model)

    coordinator.parameters = loaded_data.get("parameters", {})
    coordinator.alarms = loaded_data.get("alarms", {})
    coordinator.active_fields = list(coordinator.parameters.keys())

    await _migrate_unique_ids(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Start WebSocket listener and store reference for cleanup
    websocket_client = setup_websocket_listener(
        hass, session, coordinator, auth, coordinator.active_fields
    )
    coordinator.websocket_client = websocket_client
    setup_clock_sync(hass, entry, coordinator)

    if not hass.services.has_service(DOMAIN, SERVICE_RESTART_CONNECTION):

        async def _handle_restart_connection(call: ServiceCall) -> None:
            await _async_restart_connection(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_RESTART_CONNECTION,
            _handle_restart_connection,
            schema=SERVICE_RESTART_CONNECTION_SCHEMA,
        )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Handle unloading of an entry (disable or remove)."""
    # Stop WebSocket client if it exists
    if entry.entry_id in hass.data.get(DOMAIN, {}):
        coordinator = hass.data[DOMAIN][entry.entry_id]
        if hasattr(coordinator, 'websocket_client'):
            await coordinator.websocket_client.stop()
            _LOGGER.debug("WebSocket client stopped for entry %s", entry.entry_id)

    # Unload platforms
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    # Clean up data
    if unload_ok:
        # Remove coordinator data
        if entry.entry_id in hass.data.get(DOMAIN, {}):
            hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle removal of an entry (only when actually deleted)."""
    # Clean up encrypted credentials only when entry is removed
    if "credential_id" in entry.data:
        credential_store = CredentialStore(hass)
        await credential_store.async_load()
        await credential_store.async_remove(entry.data["credential_id"])
        _LOGGER.debug("Removed encrypted credentials for entry %s", entry.entry_id)


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
