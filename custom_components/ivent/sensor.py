"""Podpora za i-Vent senzorje."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import (
    PERCENTAGE, REVOLUTIONS_PER_MINUTE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, UnitOfTime,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .backend import IVentSensorBackend
from .airflow import DIRECTIONS, DIRECTION_STOPPED, airflow_direction
from .const import CONF_MODE, DOMAIN, MODE_CLOUD, MODE_HYBRID, MODE_LOCAL
from .coordinator import IVentConfigEntry, IVentCoordinator, IVentDeviceData, IVentGroupData
from .entity import IVentGroupEntity, IVentDeviceEntity
from .unit_diagnostics import IVentUnitDiagnosticsCoordinator

PARALLEL_UPDATES = 1

# GroupProfile field -> unique-id suffix, and GroupProfile field -> translation key.
PROFILE_DURATION_KEYS: dict[str, str] = {
    "boostTime": "boost_time",
    "snoozeTime": "snooze_time",
    "sleepModeDuration1": "sleep_mode_duration_1",
    "sleepModeDuration2": "sleep_mode_duration_2",
}
PROFILE_DURATION_TRANSLATION_KEYS: dict[str, str] = {
    "boostTime": "boost_duration",
    "snoozeTime": "snooze_duration",
    "sleepModeDuration1": "night1_duration",
    "sleepModeDuration2": "night2_duration",
}


# key -> (unit, device class, state class)
UNIT_READINGS: dict[str, tuple[str, SensorDeviceClass | None, SensorStateClass]] = {
    "fan_power": (PERCENTAGE, None, SensorStateClass.MEASUREMENT),
    "rpm": (REVOLUTIONS_PER_MINUTE, None, SensorStateClass.MEASUREMENT),
    "work_time": (UnitOfTime.SECONDS, SensorDeviceClass.DURATION, SensorStateClass.TOTAL_INCREASING),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IVentConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Nastavi senzor entitete iz konfiguracijskega vnosa."""
    coordinator: IVentCoordinator = entry.runtime_data.coordinator

    added_entities: set[str] = set()
    client = entry.runtime_data.client
    readings = (IVentUnitDiagnosticsCoordinator(hass, coordinator, client)
                if isinstance(client, IVentSensorBackend) else None)

    def _add_new_entities() -> None:
        if coordinator.data is None:
            return
            
        new_entities: list[SensorEntity] = []

        entry_id = coordinator.config_entry.entry_id

        for group in coordinator.data.groups_by_id.values():
            uid1 = f"{entry_id}_{group.id}_work_mode_changed_at"
            if uid1 not in added_entities:
                added_entities.add(uid1)
                new_entities.append(IVentTimestampSensor(coordinator, group, "work_mode_changed_at"))

            uid2 = f"{entry_id}_{group.id}_special_mode_ends_at"
            if uid2 not in added_entities:
                added_entities.add(uid2)
                new_entities.append(IVentTimestampSensor(coordinator, group, "special_mode_ends_at"))

            for profile_key, key in PROFILE_DURATION_KEYS.items():
                uid_d = f"{entry_id}_{group.id}_{key}"
                if uid_d not in added_entities:
                    added_entities.add(uid_d)
                    new_entities.append(IVentProfileDurationSensor(coordinator, group, profile_key))

        for device in coordinator.data.devices_by_mac.values():
            uid_ip = f"{device.mac_address}_ip_address"
            if device.ip and uid_ip not in added_entities:
                added_entities.add(uid_ip)
                new_entities.append(IVentIpAddressSensor(coordinator, device))

            uid = f"{device.mac_address}_rssi"
            if uid not in added_entities:
                added_entities.add(uid)
                new_entities.append(IVentRssiSensor(coordinator, device))

            uid_direction = f"{device.mac_address}_airflow_direction"
            if uid_direction not in added_entities:
                added_entities.add(uid_direction)
                new_entities.append(IVentAirflowDirectionSensor(coordinator, device))

        if readings is not None:
            for device in coordinator.data.devices_by_mac.values():
                for key in UNIT_READINGS:
                    uid_reading = f"{device.mac_address}_{key}"
                    if uid_reading not in added_entities:
                        added_entities.add(uid_reading)
                        new_entities.append(
                            IVentUnitReadingSensor(coordinator, readings, device, key))

        if new_entities:
            async_add_entities(new_entities)

    async_add_entities([IVentConnectionModeSensor(entry)])
    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))


# ---------------------------------------------------------------------------
# Servisna naprava "i-Vent System": način povezave
# ---------------------------------------------------------------------------

class IVentConnectionModeSensor(SensorEntity):
    """Kateri način povezave je nastavljen: samo oblak, samo lokalno ali kombinirano.

    Vrednost se spremeni samo z rekonfiguracijo (ta ponovno naloži vnos), zato
    entiteta ne potrebuje koordinatorja in je vedno na voljo.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "connection_mode"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [MODE_CLOUD, MODE_LOCAL, MODE_HYBRID]
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: IVentConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_connection_mode"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def native_value(self) -> str:
        mode = self._entry.data.get(CONF_MODE, MODE_CLOUD)
        return mode if mode in self._attr_options else MODE_CLOUD


# ---------------------------------------------------------------------------
# Device (physical unit) sensors
# ---------------------------------------------------------------------------

class IVentRssiSensor(IVentDeviceEntity, SensorEntity):
    """Senzor za moč signala (RSSI) i-Vent naprave.

    unique_id: {mac_address}_rssi  (stable — MAC never changes)
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT

    def __init__(self, coordinator: IVentCoordinator, device_data: IVentDeviceData) -> None:
        super().__init__(coordinator, device_data)
        self._attr_unique_id = f"{self._device_mac}_rssi"
        self._attr_translation_key = "rssi"

    @property
    def native_value(self) -> int | None:
        device = self._device
        return device.rssi if device else None


class IVentIpAddressSensor(IVentDeviceEntity, SensorEntity):
    """IP address of a unit (local and combined mode).

    unique_id: {mac_address}_ip_address
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "ip_address"

    def __init__(self, coordinator: IVentCoordinator, device_data: IVentDeviceData) -> None:
        super().__init__(coordinator, device_data)
        self._attr_unique_id = f"{self._device_mac}_ip_address"

    @property
    def native_value(self) -> str | None:
        device = self._device
        return device.ip if device else None


class IVentAirflowDirectionSensor(IVentDeviceEntity, SensorEntity):
    """Current airflow direction of a unit, computed from its group state.

    The direction alternates between two coordinator updates, so the entity
    schedules its own state write for the next change.

    unique_id: {mac_address}_airflow_direction
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = DIRECTIONS
    _attr_translation_key = "airflow_direction"

    def __init__(self, coordinator: IVentCoordinator, device_data: IVentDeviceData) -> None:
        super().__init__(coordinator, device_data)
        self._attr_unique_id = f"{self._device_mac}_airflow_direction"
        self._cancel_timer: CALLBACK_TYPE | None = None

    @property
    def available(self) -> bool:
        device = self._device
        return super().available and device is not None and device.alive

    def _compute(self) -> tuple[str | None, int | None]:
        device = self._device
        if device is None or self.coordinator.data is None:
            return None, None
        group = self.coordinator.data.groups_by_id.get(device.group_id)
        if group is None:
            return None, None
        changed_at = group.work_mode_changed_at
        if device.lid_closed:
            return DIRECTION_STOPPED, None
        return airflow_direction(
            work_mode=group.work_mode,
            special_mode=group.special_mode,
            bypass_rotation=group.bypass_rotation,
            changed_at=changed_at.timestamp() if changed_at else None,
            profile=group.profile,
            reverse_flow=device.reverse_flow,
            now=dt_util.utcnow().timestamp(),
            duration_in=group.remote.get("current_mode_duration_in"),
            duration_out=group.remote.get("current_mode_duration_out"),
        )

    @property
    def native_value(self) -> str | None:
        return self._compute()[0]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._schedule_next_change()

    async def async_will_remove_from_hass(self) -> None:
        self._stop_timer()
        await super().async_will_remove_from_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        super()._handle_coordinator_update()
        self._schedule_next_change()

    @callback
    def _stop_timer(self) -> None:
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _schedule_next_change(self) -> None:
        self._stop_timer()
        remaining = self._compute()[1]
        if remaining is None:
            return
        # Whole seconds: the formula changes on a second boundary.
        when = dt_util.utcnow().replace(microsecond=0) + timedelta(seconds=remaining)
        self._cancel_timer = async_track_point_in_utc_time(
            self.hass, self._handle_timer, when
        )

    @callback
    def _handle_timer(self, _now: datetime) -> None:
        self._cancel_timer = None
        self.async_write_ha_state()
        self._schedule_next_change()


class IVentUnitReadingSensor(IVentDeviceEntity, SensorEntity):
    """A value read from the unit itself (local and combined mode).

    unique_id: {mac_address}_{key}
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: IVentCoordinator,
        readings: IVentUnitDiagnosticsCoordinator,
        device_data: IVentDeviceData,
        key: str,
    ) -> None:
        super().__init__(coordinator, device_data)
        self._readings = readings
        self._key = key
        self._attr_unique_id = f"{self._device_mac}_{key}"
        self._attr_translation_key = key
        unit, device_class, state_class = UNIT_READINGS[key]
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        if device_class is SensorDeviceClass.DURATION:
            self._attr_suggested_unit_of_measurement = UnitOfTime.HOURS
            self._attr_suggested_display_precision = 0

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._readings.async_add_listener(
            self.async_write_ha_state, self._device_mac))
        await self._readings.async_request_refresh()

    @property
    def available(self) -> bool:
        device = self._device
        return (super().available and device is not None and device.alive
                and self._device_mac in self._readings.data)

    @property
    def native_value(self) -> int | None:
        return self._readings.data.get(self._device_mac, {}).get(self._key)


# ---------------------------------------------------------------------------
# Group (zone) sensors
# ---------------------------------------------------------------------------

class IVentTimestampSensor(IVentGroupEntity, SensorEntity):
    """Generični senzor za časovne znamke iz API-ja.

    unique_id: {entry_id}_{group_id}_{key}  (stable — group_id is immutable API int)
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self,
        coordinator: IVentCoordinator,
        group_data: IVentGroupData,
        key: str,
    ) -> None:
        super().__init__(coordinator, group_data)
        self._key = key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{self._group_id}_{key}"
        self._attr_translation_key = key

    @property
    def native_value(self) -> datetime | None:
        group = self._group
        if group is None:
            return None
        return (
            group.work_mode_changed_at
            if self._key == "work_mode_changed_at"
            else group.special_mode_ends_at
        )


class IVentProfileDurationSensor(IVentGroupEntity, SensorEntity):
    """Duration stored in the group profile (boost, snooze, night modes).

    The value is in seconds. Only local and hybrid mode decode the profile;
    in cloud mode the sensor has no value.

    unique_id: {entry_id}_{group_id}_{key}  (stable — group_id is immutable API int)
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS

    def __init__(
        self,
        coordinator: IVentCoordinator,
        group_data: IVentGroupData,
        profile_key: str,
    ) -> None:
        super().__init__(coordinator, group_data)
        self._profile_key = profile_key
        key = PROFILE_DURATION_KEYS[profile_key]
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{self._group_id}_{key}"
        self._attr_translation_key = PROFILE_DURATION_TRANSLATION_KEYS[profile_key]

    @property
    def native_value(self) -> int | None:
        group = self._group
        if group is None:
            return None
        return group.profile.get(self._profile_key)
