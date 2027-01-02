"""Podpora za i-Vent stikala."""
from __future__ import annotations

import re
import time
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    API_MODE_SPECIAL_OFF,
    API_MODE_NIGHT1,
    API_MODE_NIGHT2,
    API_MODE_SNOOZE,
    API_MODE_BOOST,
)
from .coordinator import IVentConfigEntry, IVentCoordinator, IVentGroupData, IVentDeviceData
from .entity import IVentGroupEntity, IVentDeviceEntity, IVentScheduleEntity
from .api import IVentScheduleItem

PARALLEL_UPDATES = 1


def _remove_replaced_switches(hass: HomeAssistant, entry_id: str) -> None:
    """The LED and buzzer switches were replaced by selects in 0.5.0."""
    registry = er.async_get(hass)
    old = re.compile(rf"{re.escape(entry_id)}_\d+_(led|buzzer)")
    for entity in er.async_entries_for_config_entry(registry, entry_id):
        if entity.domain == "switch" and old.fullmatch(entity.unique_id):
            registry.async_remove(entity.entity_id)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IVentConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Nastavi switch entitete iz konfiguracijskega vnosa."""
    coordinator: IVentCoordinator = entry.runtime_data.coordinator

    added_entities: set[str] = set()

    _remove_replaced_switches(hass, entry.entry_id)

    def _add_new_entities() -> None:
        if coordinator.data is None:
            return
            
        new_entities: list[SwitchEntity] = []

        entry_id = coordinator.config_entry.entry_id

        # Urniki
        for schedule in coordinator.data.schedules_by_id.values():
            uid = f"{entry_id}_schedule_{schedule['meta']['schedule_id']}"
            if uid not in added_entities:
                added_entities.add(uid)
                new_entities.append(IVentScheduleSwitch(coordinator, schedule))

        # Skupine
        for group in coordinator.data.groups_by_id.values():
            for api_mode in ("night1", "night2", "snooze", "boost"):
                uid_special = f"{entry_id}_{group.id}_{api_mode}"
                if uid_special not in added_entities:
                    added_entities.add(uid_special)
                    api_mode_map = {"night1": API_MODE_NIGHT1, "night2": API_MODE_NIGHT2, "snooze": API_MODE_SNOOZE, "boost": API_MODE_BOOST}
                    new_entities.append(IVentSpecialModeSwitch(coordinator, group, api_mode, api_mode_map[api_mode]))

        # Naprave
        for device in coordinator.data.devices_by_mac.values():
            uid_rev = f"{device.mac_address}_reverse_flow"
            if uid_rev not in added_entities:
                added_entities.add(uid_rev)
                new_entities.append(IVentReverseFlowSwitch(coordinator, device))

        if new_entities:
            async_add_entities(new_entities)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))


# ---------------------------------------------------------------------------
# Group switches — all use IVentGroupEntity._group property (O(1))
# ---------------------------------------------------------------------------

class IVentSpecialModeSwitch(IVentGroupEntity, SwitchEntity):
    """Generično stikalo za posebne načine delovanja (Boost, Night, Snooze)."""

    def __init__(
        self,
        coordinator: IVentCoordinator,
        group_data: IVentGroupData,
        translation_key: str,
        api_mode: str,
    ) -> None:
        super().__init__(coordinator, group_data)
        self._api_mode = api_mode
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{self._group_id}_{api_mode.lower()}"
        self._attr_translation_key = translation_key

    @property
    def is_on(self) -> bool:
        group = self._group
        actual = group is not None and group.special_mode == self._api_mode
        return self._get_optimistic_attr("is_on", actual)  # type: ignore[no-any-return]

    async def async_turn_on(self, **kwargs: Any) -> None:
        payload = self._prepare_payload({"special_mode": self._api_mode})
        await self._async_handle_write("is_on", True, self.async_update_group(payload))

    async def async_turn_off(self, **kwargs: Any) -> None:
        payload = self._prepare_payload({"special_mode": API_MODE_SPECIAL_OFF})
        await self._async_handle_write("is_on", False, self.async_update_group(payload))


# ---------------------------------------------------------------------------
# Schedule switch — uses O(1) schedules_by_id lookup
# ---------------------------------------------------------------------------

class IVentScheduleSwitch(IVentScheduleEntity, SwitchEntity):
    """Stikalo za vklop/izklop urnika."""


    def __init__(self, coordinator: IVentCoordinator, schedule_data: IVentScheduleItem) -> None:
        super().__init__(coordinator, schedule_data)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_schedule_{self._schedule_id}"
        self._attr_translation_key = "schedule"

    @property
    def is_on(self) -> bool:
        schedule = self._schedule
        actual = schedule is not None and schedule["header"]["schedule_item_enabled"]
        return self._get_optimistic_attr("is_on", actual)  # type: ignore[no-any-return]

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_handle_write("is_on", True, self.async_update_schedule_enabled(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_handle_write("is_on", False, self.async_update_schedule_enabled(False))


# ---------------------------------------------------------------------------
# Device switch — uses IVentDeviceEntity base (stable MAC-based identity)
# ---------------------------------------------------------------------------

class IVentReverseFlowSwitch(IVentDeviceEntity, SwitchEntity):
    """Stikalo za obratni pretok zraka fizične enote.

    unique_id: {mac_address}_reverse_flow  (stable — MAC never changes)
    """


    def __init__(self, coordinator: IVentCoordinator, device_data: IVentDeviceData) -> None:
        super().__init__(coordinator, device_data)
        self._attr_unique_id = f"{self._device_mac}_reverse_flow"
        self._attr_translation_key = "reverse_flow"

    @property
    def is_on(self) -> bool:
        device = self._device
        actual = device is not None and device.reverse_flow
        return self._get_optimistic_attr("is_on", actual)  # type: ignore[no-any-return]

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_handle_write("is_on", True, self.async_update_device({"reverse_flow": True}))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_handle_write("is_on", False, self.async_update_device({"reverse_flow": False}))
