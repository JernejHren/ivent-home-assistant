"""Latest i-Vent firmware versions, as published by the i-Vent cloud.

Each hardware generation has its own firmware line (major 2, 3 or 4). Like the
official app, a unit is only compared with the latest stable version of its own
major; there is no upgrade from one major to another.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_MODE, DOMAIN, MODE_CLOUD, MODE_LOCAL, OPT_FIRMWARE_CHECK

_LOGGER = logging.getLogger(__name__)

# Public endpoint: no API key and no location ID are sent.
FIRMWARE_URL = "https://cloud.i-vent.com/api/v1/firmware/latest"
FIRMWARE_MAJORS = (2, 3, 4)
UPDATE_INTERVAL = timedelta(hours=24)
RETRY_INTERVAL = timedelta(hours=1)
REQUEST_TIMEOUT = 10


def firmware_check_default(mode: str) -> bool:
    """The check is opt-in in local mode, which otherwise needs no internet."""
    return mode != MODE_LOCAL


def firmware_check_enabled(entry: ConfigEntry) -> bool:
    mode = entry.data.get(CONF_MODE, MODE_CLOUD)
    return bool(entry.options.get(OPT_FIRMWARE_CHECK, firmware_check_default(mode)))


def split_version(value: Any) -> tuple[int, int, int, int] | None:
    """204070000 -> (2, 4, 7, 0); None when the value is not a version number."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number < 10**8:
        return None
    return (number // 10**8, number // 10**6 % 100, number // 10**4 % 100, number % 10**4)


def format_version(value: Any) -> str | None:
    """204070000 -> "2.4.7", 401000019 -> "4.1.0.19"."""
    parts = split_version(value)
    if parts is None:
        return None
    major, minor, patch, build = parts
    text = f"{major}.{minor}.{patch}"
    return f"{text}.{build}" if build else text


def parse_latest(payload: Any) -> dict[int, int]:
    """Latest stable version number per major."""
    latest: dict[int, int] = {}
    if not isinstance(payload, list):
        return latest
    for item in payload:
        if not isinstance(item, dict):
            continue
        channel = str(item.get("channel", "")).lower().removeprefix("channel_")
        parts = split_version(item.get("version"))
        if channel != "stable" or parts is None or parts[0] not in FIRMWARE_MAJORS:
            continue
        version = int(item["version"])
        latest[parts[0]] = max(version, latest.get(parts[0], 0))
    return latest


async def async_fetch_latest(hass: HomeAssistant) -> dict[int, int]:
    async with asyncio.timeout(REQUEST_TIMEOUT):
        response = await async_get_clientsession(hass).get(FIRMWARE_URL)
        response.raise_for_status()
        return parse_latest(await response.json())


class IVentFirmwareCoordinator(DataUpdateCoordinator[dict[int, int]]):
    """Fetches the version list once a day and remembers the last result."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_firmware", update_interval=UPDATE_INTERVAL)
        self._store: Store[dict[str, int]] = Store(hass, 1, f"{DOMAIN}.firmware")
        self.data = {}

    async def async_load(self) -> None:
        """Restore the last known versions, so an offline restart keeps them."""
        stored = await self._store.async_load()
        if stored:
            self.data = {int(major): version for major, version in stored.items()}

    async def _async_update_data(self) -> dict[int, int]:
        try:
            latest = await async_fetch_latest(self.hass)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            self.update_interval = RETRY_INTERVAL
            raise UpdateFailed(f"Cannot fetch firmware versions: {err}") from err
        if not latest:
            self.update_interval = RETRY_INTERVAL
            raise UpdateFailed("The firmware version list has no stable versions")
        self.update_interval = UPDATE_INTERVAL
        await self._store.async_save({str(major): v for major, v in latest.items()})
        return latest
