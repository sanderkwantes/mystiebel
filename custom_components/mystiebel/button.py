"""Manual device clock synchronization."""

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.entity import EntityCategory

from .const import DOMAIN
from .device_clock import async_sync_clock, can_sync, supports_sync
from .sensor import MyStiebelBaseEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    if supports_sync(coordinator):
        async_add_entities([SyncClockButton(coordinator)])


class SyncClockButton(MyStiebelBaseEntity, ButtonEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "sync_clock"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:clock-sync-outline"

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"mystiebel_{coordinator.installation_id}_sync_clock"

    @property
    def available(self):
        return super().available and can_sync(self.coordinator)

    async def async_press(self):
        await async_sync_clock(self.coordinator)
