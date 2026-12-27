"""Airflow direction computed from the group state."""
import copy
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.ivent.airflow import airflow_direction

from .conftest import MOCK_INFO_DATA

CHANGED = 1_000_000


def _calc(seconds, reverse=False, **kwargs):
    args = {
        "work_mode": "IVentRecuperation3", "special_mode": "IVentSpecialOff",
        "bypass_rotation": "BypassForward", "changed_at": CHANGED,
        "profile": {}, "reverse_flow": reverse, "now": CHANGED + seconds,
    }
    args.update(kwargs)
    return airflow_direction(**args)


@pytest.mark.parametrize(
    ("seconds", "reverse", "expected"),
    [
        (0, False, ("inwards", 65)),
        (64, False, ("inwards", 1)),
        (65, False, ("outwards", 65)),
        (130, False, ("inwards", 65)),
        (4, True, ("inwards", 1)),     # still the previous half cycle
        (5, True, ("outwards", 65)),
        (70, True, ("inwards", 65)),
    ],
)
def test_recuperation(seconds, reverse, expected):
    assert _calc(seconds, reverse) == expected


def test_durations_from_profile_and_bypass():
    profile = {"recuperation3TimeIn": 40, "recuperation3TimeOut": 50, "bypassTime": 600}
    assert _calc(45, profile=profile) == ("outwards", 45)
    assert _calc(45, work_mode="IVentBypass1", profile=profile) == ("inwards", 555)
    assert _calc(1800, work_mode="IVentBypass2") == ("outwards", 1800)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"changed_at": None},
        {"work_mode": "IVentCustom"},
    ],
)
def test_unverified_cases_are_unknown(kwargs):
    assert _calc(10, **kwargs) == (None, None)


def test_boost_is_computed_like_the_work_mode():
    assert _calc(10, special_mode="IVentBoost") == _calc(10)


@pytest.mark.parametrize("special", ["IVentSnooze", "IVentNight1", "IVentNight2"])
def test_snooze_and_night_are_stopped(special):
    assert _calc(10, special_mode=special) == ("stopped", None)


def test_boost_while_off_needs_reported_durations():
    off = {"work_mode": "IVentWorkOff", "special_mode": "IVentBoost"}
    assert _calc(10, **off) == (None, None)
    assert _calc(10, duration_in=65, duration_out=65, **off) == ("inwards", 55)


def test_reverse_rotation_flips_summer_mode_only():
    bypass = {"work_mode": "IVentBypass1", "bypass_rotation": "BypassReverse"}
    assert _calc(10, **bypass) == ("outwards", 1790)
    assert _calc(10, True, **bypass) == ("inwards", 1795)
    assert _calc(10, bypass_rotation="BypassReverse") == ("inwards", 55)


def test_reported_durations_win_over_profile():
    profile = {"recuperation3TimeIn": 40, "recuperation3TimeOut": 40}
    assert _calc(45, profile=profile, duration_in=50, duration_out=60) == ("inwards", 5)
    assert _calc(45, profile=profile, duration_in=0, duration_out=0) == ("outwards", 35)


def test_off_is_stopped():
    assert _calc(10, work_mode="IVentWorkOff") == ("stopped", None)


async def test_sensor_changes_without_new_data(
    hass: HomeAssistant, mock_config_entry, mock_api_client, freezer
):
    """The entity flips on its own, between two coordinator updates."""
    data = copy.deepcopy(MOCK_INFO_DATA)
    group = data["groups"][0]
    group["remote"].update(
        work_mode="IVentRecuperation1", special_mode="IVentSpecialOff",
        work_mode_changed_at=int(dt_util.utcnow().timestamp()),
    )
    group["devices"][0].update(alive=True, reverse_flow=False)
    mac = group["devices"][0]["mac_address"]
    mock_api_client.async_get_info.return_value = data
    er.async_get(hass).async_get_or_create(
        "sensor", "ivent", f"{mac}_airflow_direction",
        config_entry=mock_config_entry, suggested_object_id="smer", disabled_by=None,
    )
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.smer").state == "inwards"

    for expected in ("outwards", "inwards"):
        freezer.tick(timedelta(seconds=65))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.smer").state == expected

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
