# Changelog

## 0.5.0 — 2027-01-02

### Breaking changes
- **The LED and buzzer switches are removed** and replaced by the *LED mode* and *Warning sound* selects. Automations, scripts and dashboards that use the old switches must be changed: call `select.select_option` with the option `off` or `on` instead of `switch.turn_off` / `switch.turn_on`. The old entities are removed from Home Assistant on update.

### Added
- **LED mode and warning sound selects per group**, with all modes the official app offers (*off*, *on*, *errors only*, and for the sound also *on, errors muted*).
- **Unit readings** (local and combined mode), diagnostic and disabled by default: *Fan power* (%), *Fan speed* (rpm) and *Working time*. Each unit is asked once a minute, and only when at least one of its sensors is enabled. A stopped unit keeps reporting its last rpm, so 0 is shown then.

## 0.4.0 — 2026-12-27

### Added
- **Airflow direction sensor per unit** (#22), diagnostic and disabled by default: *Inwards*, *Outwards* or *Stopped*. It is computed from the group state and the unit's reverse flow setting, so it needs no extra requests. It follows the calculation of the official app, except that it shows *stopped* during Snooze and Night modes. When the durations are not reported (cloud mode), the defaults are used (65 s recuperation, 30 min summer mode).
- **Cover closed sensor per unit**: on while the unit cover is pushed closed. The airflow direction shows *stopped* then, and the general problem sensor no longer counts it.
- **IP address sensor per unit** (local and combined mode).
- **Firmware update entity per unit**, a notice only: nothing is installed. Like the official app, a unit is compared with the latest stable firmware of its own major version (2, 3 or 4). The list is read once a day from the i-Vent cloud, without key or location ID. On by default in cloud and combined mode, **off by default in local mode**; change it in the integration options.

## 0.3.3 — 2026-12-17

### Fixed
- **No more `DeviceInfo` deprecation warnings on Home Assistant 2026.12** (#18, #19, thanks to @jasasonc). Home Assistant 2026.12 turned `DeviceInfo` from a dictionary into a dataclass, so updating it like a dictionary logged "Detected code that ... deprecated" warnings and would stop working in HA 2027.12. The group and device entities now build a new `DeviceInfo` instead of changing the existing one. Older Home Assistant versions keep working.

### Changed
- **Less work on every state update** (#20). In local and combined mode the Master pushes updates every few seconds, and each update rebuilt the device info of every entity. It is now rebuilt only when the group or device name or the firmware version really changes.

### Tests
- Added a test that refreshing group and device info raises no deprecation warning, and that nothing is rebuilt when nothing changed.

## 0.3.2 — 2026-11-26

### Added
- **Group profile duration sensors** (#16, thanks to @jasasonc). Four diagnostic sensors per group, disabled by default: *Boost duration*, *Snooze duration*, *Night mode 1 duration* and *Night mode 2 duration*, in seconds. The values come from the group profile reported by the Location Master, so they are available in local and combined mode only; in cloud mode they have no value.

### Fixed
- **"Special mode ends at" no longer shows a stale time** (#15, thanks to @jasasonc). After a Boost, Snooze or Night mode was cancelled the device keeps the old end timestamp, so the sensor kept showing it. It now reports *unknown* whenever no special mode is active.

## 0.3.1 — 2026-11-25

### Fixed
- **`fan.set_preset_mode` now works.** The fan entity advertised the preset feature (Normal / Bypass) but did not implement the service, so the call failed with a `NotImplementedError` in a background task and nothing was sent to the device (#12, thanks to @jasasonc).
- **Changing the preset no longer touches speed or on/off state** (#13). The current speed is kept and a switched-off fan stays off. On the reserved **iVent** group the preset is applied to every real group while each keeps its own speed and off state, matching the ventilation mode select.

### Tests
- Added tests for preset changes (speed preserved, off state preserved, invalid preset, optimistic rollback, fan-out from the iVent group).

## 0.3.0 — 2026-10-14

**Local control.** Three selectable modes — cloud only, local only, combined — chosen when adding the integration and changeable later via *Reconfigure* (entities are not duplicated).

### Added
- **Local mode** over UDP port 1028 (Location Master): instant state via push, rare polling (120 s) as a safety net, Master auto-discovery or manual IP/MAC/location ID.
- **Combined mode**: state and commands local; cloud for schedules, new groups and as write fallback when the Master is unreachable. Optional *cloud state when Master unreachable*.
- Backend abstraction (`IVentBackend`) and standalone `ivent_local` library (codec, transport, client) with a fake-device test harness.
- Diagnostics redact the location ID and Master MAC; `tools/sanitize_capture.py` for anonymising captures.
- **Automatic Master follow**: when another unit becomes Location Master, the integration switches to it after 2 consecutive adverts (only after it answers; new IP/MAC saved in the entry; retry after 60 s if unreachable). No reconfiguration needed.
- **Connection mode** diagnostic sensor on the "i-Vent System" device (cloud only / local only / combined).
- **Buttons** (local/combined only): *Find device* (Beacon, verified on real hardware incl. the Master unit; on the Master unit itself the command is sent directly because the Master ignores a forwarded command addressed to itself) and *Reset filter alarm* (FilterCleaned, verified on real hardware).
- `docs/local-testing-checklist.md`.

### Changed
- Config entry version 4 (existing entries migrate to `mode=cloud`). **Downgrading to ≤0.2.6 is not possible without removing the entry.**
- Cloud only: location ID is now **required** (the API has no location listing). Hybrid: optional, obtained by local discovery.
- Entry titles: "i-Vent Cloud / Local / Hybrid" (the location ID is no longer in the title).
- `iot_class` is now `local_push` (cloud-only mode still polls every 60 s).
- Uses `via_device_id` and `OptionsFlowWithReload` on current Home Assistant (no deprecation warnings on 2026.x).

### Quality
- `ConfigEntry.runtime_data` instead of `hass.data`; `icons.json`; translated exceptions; diagnostic sensors (RSSI, timestamps) disabled by default for new installs; strict mypy clean; removal instructions in README; test coverage 96 %.

### Devices
- Groups, devices and schedules that the server no longer reports stay in Home Assistant as unavailable and can be deleted by hand from the device page (active ones cannot be deleted).
- Optional setting *Automatically remove …* (off by default, all modes): removes them after 3 consecutive successful updates without them. An empty response or a failed update never removes anything. Removal also deletes their entities, so a group that returns gets new entities.
- Switching to local-only mode leaves the (unavailable) schedule switches until deleted by hand or auto-removal is on.

### Fixed
- Group "iVent" (all devices) works in local mode (verified on a real installation): the command is repeated on every group with devices.
- (from 0.2.6) Group "iVent" (id 1, all devices) now repeats the command on every group with devices.

### Known limitations
- Cloud only: changes made in the official app appear in HA after up to ~60 s (polling, interval not configurable).
- Local: no schedules, no group creation; deleting a group and moving a device between groups are untested; one local location per Home Assistant.
