"""Firmware notice."""
import copy

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.ivent.firmware import (
    firmware_check_enabled, format_version, parse_latest,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import MOCK_INFO_DATA

UID = "AA:BB:CC:DD:EE:FF_firmware"


def test_format_version():
    assert format_version(204070000) == "2.4.7"
    assert format_version("401000019") == "4.1.0.19"
    assert format_version("1.2.3") is None
    assert format_version(0) is None
    assert format_version(None) is None


def test_parse_latest_keeps_stable_known_majors():
    assert parse_latest([
        {"major": 2, "version": 204070000, "channel": "stable"},
        {"major": 2, "version": 205000000, "channel": "beta"},
        {"major": 4, "version": 401000019, "channel": "channel_stable"},
        {"major": 5, "version": 500000000, "channel": "stable"},
        {"version": "x", "channel": "stable"},
        "junk",
    ]) == {2: 204070000, 4: 401000019}
    assert parse_latest({"error": "x"}) == {}


@pytest.mark.parametrize(("mode", "options", "expected"), [
    ("cloud", {}, True),
    ("hybrid", {}, True),
    ("local", {}, False),
    ("local", {"firmware_check": True}, True),
    ("cloud", {"firmware_check": False}, False),
])
def test_default_per_mode(mode, options, expected):
    entry = MockConfigEntry(domain="ivent", data={"mode": mode}, options=options)
    assert firmware_check_enabled(entry) is expected


async def _setup(hass, entry, client, version):
    data = copy.deepcopy(MOCK_INFO_DATA)
    data["groups"][0]["devices"][0]["firmware_version"] = version
    client.async_get_info.return_value = data
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    entity_id = er.async_get(hass).async_get_entity_id("update", "ivent", UID)
    return hass.states.get(entity_id) if entity_id else None


@pytest.mark.parametrize(("installed", "state", "latest"), [
    (204070000, "off", "2.4.7"),
    (204060000, "on", "2.4.7"),
    (205000000, "off", "2.4.7"),   # newer than stable (beta)
    (301000000, "on", "3.2.7"),    # compared within major 3 only
    (401000019, "unknown", None),  # no version published for major 4
])
async def test_compares_within_own_major(
    hass: HomeAssistant, mock_config_entry, mock_api_client, mock_firmware_latest,
    installed, state, latest,
):
    mock_firmware_latest.return_value = {2: 204070000, 3: 302070000}
    result = await _setup(hass, mock_config_entry, mock_api_client, installed)
    assert result.state == state
    assert result.attributes["latest_version"] == latest
    assert result.attributes["supported_features"] == 0


async def test_unreachable_cloud_is_unknown(
    hass: HomeAssistant, mock_config_entry, mock_api_client, mock_firmware_latest,
):
    mock_firmware_latest.side_effect = aiohttp.ClientError("offline")
    result = await _setup(hass, mock_config_entry, mock_api_client, 204060000)
    assert result.state == "unknown"


async def test_last_result_survives_offline_restart(
    hass: HomeAssistant, hass_storage, mock_config_entry, mock_api_client,
    mock_firmware_latest,
):
    hass_storage["ivent.firmware"] = {
        "version": 1, "key": "ivent.firmware", "data": {"2": 204070000}}
    mock_firmware_latest.side_effect = aiohttp.ClientError("offline")
    result = await _setup(hass, mock_config_entry, mock_api_client, 204060000)
    assert result.state == "on"


async def test_switching_off_removes_entity(
    hass: HomeAssistant, mock_config_entry, mock_api_client, mock_firmware_latest,
):
    assert await _setup(hass, mock_config_entry, mock_api_client, 204070000)
    mock_firmware_latest.reset_mock()
    hass.config_entries.async_update_entry(
        mock_config_entry, options={"firmware_check": False})
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert er.async_get(hass).async_get_entity_id("update", "ivent", UID) is None
    mock_firmware_latest.assert_not_called()
