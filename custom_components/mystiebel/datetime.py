"""Date/time controls for MyStiebel."""

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.helpers.entity import EntityCategory

from .const import DOMAIN
from .coordinator import DEVICE_TIME_REGISTER
from .hot_water_plus import END, REQUEST, async_set_deadline, current_deadline
from .sensor import MyStiebelBaseEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    if {DEVICE_TIME_REGISTER, END, REQUEST}.issubset(coordinator.active_fields) and (
        "read_write" in coordinator.parameters[END]["access"]
    ):
        async_add_entities([HotWaterPlusEnd(coordinator)])


class HotWaterPlusEnd(MyStiebelBaseEntity, DateTimeEntity):
    """End time in Home Assistant's time frame, independent of boiler clock drift."""

    _attr_has_entity_name = True
    _attr_translation_key = "hot_water_plus_end"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"mystiebel_{coordinator.installation_id}_hot_water_plus_end"
        )

    @property
    def native_value(self):
        return current_deadline(self.coordinator)

    async def async_set_value(self, value):
        await async_set_deadline(self.coordinator, value)
