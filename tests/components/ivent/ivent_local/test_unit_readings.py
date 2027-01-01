"""Readings asked from single units."""
import asyncio
from unittest.mock import patch

from homeassistant.helpers import entity_registry as er

from custom_components.ivent.const import DOMAIN, MODE_LOCAL
from custom_components.ivent.ivent_local import convert as cv
from custom_components.ivent.ivent_local import wire
from custom_components.ivent.local_backend import IVentLocalBackend

from .conftest import FAKE_MACS
from .test_e2e_local import LOC, _entry


def test_decode_stopped_unit_has_zero_rpm():
    raw = wire.enc_fields([(7, 0, 480), (22, 0, 10)])
    assert cv.decode_sensor_data(raw) == {"fan_power": 0, "rpm": 0, "work_time": 10}


async def test_client_reads_unit(lab):
    assert await lab.client.async_read_sensor(FAKE_MACS[1]) == {
        "fan_power": 69, "rpm": 512, "work_time": 131517763}


async def test_only_enabled_units_are_asked(hass, lab):
    entry = _entry(MODE_LOCAL, unique_id=LOC, version=4)
    entry.add_to_hass(hass)
    backend = IVentLocalBackend(lab.client, lab.transport)
    registry = er.async_get(hass)
    with patch.object(IVentLocalBackend, "create", return_value=backend):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{FAKE_MACS[1]}_work_time")
        assert registry.async_get(entity_id).disabled
        assert lab.fake.sensor_reads == []  # all disabled: no requests

        registry.async_update_entity(entity_id, disabled_by=None)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        await asyncio.sleep(0.2)
        await hass.async_block_till_done()

        assert set(lab.fake.sensor_reads) == {FAKE_MACS[1]}
        state = hass.states.get(entity_id)
        assert round(float(state.state)) == 36533
        assert state.attributes["unit_of_measurement"] == "h"
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
