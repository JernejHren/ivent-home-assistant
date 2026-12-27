"""Firmware notice per unit. It only informs; installing is left to the i-Vent app."""
from __future__ import annotations

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import IVentConfigEntry, IVentCoordinator, IVentDeviceData
from .entity import IVentDeviceEntity
from .firmware import (
    IVentFirmwareCoordinator, firmware_check_enabled, format_version, split_version,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IVentConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if not firmware_check_enabled(entry):
        # switched off in the options: do not leave unavailable entities behind
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if entity.domain == "update":
                registry.async_remove(entity.entity_id)
        return

    coordinator: IVentCoordinator = entry.runtime_data.coordinator
    firmware = IVentFirmwareCoordinator(hass)
    await firmware.async_load()

    added: set[str] = set()

    def _add_new_entities() -> None:
        if coordinator.data is None:
            return
        new_entities: list[IVentFirmwareUpdate] = []
        for device in coordinator.data.devices_by_mac.values():
            if device.mac_address not in added:
                added.add(device.mac_address)
                new_entities.append(IVentFirmwareUpdate(coordinator, firmware, device))
        if new_entities:
            async_add_entities(new_entities)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))
    # in the background: a slow or unreachable cloud must not delay the setup
    entry.async_create_background_task(hass, firmware.async_refresh(), "ivent_firmware")


class IVentFirmwareUpdate(IVentDeviceEntity, UpdateEntity):
    """unique_id: {mac_address}_firmware"""

    _attr_device_class = UpdateDeviceClass.FIRMWARE

    def __init__(
        self,
        coordinator: IVentCoordinator,
        firmware: IVentFirmwareCoordinator,
        device_data: IVentDeviceData,
    ) -> None:
        super().__init__(coordinator, device_data)
        self._firmware = firmware
        self._attr_unique_id = f"{self._device_mac}_firmware"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._firmware.async_add_listener(self.async_write_ha_state))

    @property
    def installed_version(self) -> str | None:
        device = self._device
        return format_version(device.firmware_version) if device else None

    @property
    def latest_version(self) -> str | None:
        """Latest stable version of the unit's own major; unknown stays unknown."""
        device = self._device
        parts = split_version(device.firmware_version) if device else None
        if parts is None:
            return None
        return format_version(self._firmware.data.get(parts[0]))
