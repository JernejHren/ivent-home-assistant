"""Readings of single units, asked only for the entities that are enabled."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import IVentApiClientError
from .backend import IVentSensorBackend
from .const import DOMAIN
from .coordinator import IVentCoordinator

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL = timedelta(seconds=60)


class IVentUnitDiagnosticsCoordinator(DataUpdateCoordinator[dict[str, dict[str, int]]]):
    """Each listener passes the MAC of its unit as context; others are not asked.

    Without listeners (all entities disabled) nothing is polled at all.
    """

    def __init__(
        self, hass: HomeAssistant, main: IVentCoordinator, backend: IVentSensorBackend,
    ) -> None:
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_unit_diagnostics", update_interval=UPDATE_INTERVAL)
        self._main = main
        self._backend = backend
        self.data = {}

    async def _async_update_data(self) -> dict[str, dict[str, int]]:
        devices = self._main.data.devices_by_mac if self._main.data else {}
        macs = [m for m in set(self.async_contexts()) if m in devices and devices[m].alive]
        results = await asyncio.gather(
            *(self._backend.async_read_sensor(m) for m in macs), return_exceptions=True)
        data: dict[str, dict[str, int]] = {}
        for mac, result in zip(macs, results):
            if isinstance(result, IVentApiClientError):
                _LOGGER.debug("No readings from %s: %s", mac, result)
            elif isinstance(result, BaseException):
                raise result
            else:
                data[mac] = result
        return data
