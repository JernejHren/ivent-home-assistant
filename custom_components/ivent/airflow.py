"""Airflow direction of a single unit, computed from the group state.

The units do not need to be asked: the official app computes the direction from
the time of the last mode change, the intake/exhaust durations, the unit's
``reverse_flow`` setting and the summer mode rotation. This follows the app.
The cloud field ``airflow_direction`` is not used, it does not follow the
alternation.

Verified against local sensor readings for recuperation, summer (bypass) mode
and Boost. During Snooze and Night modes the fans stand still, so the result is
"stopped" (the app keeps showing a direction during Snooze).
"""
from __future__ import annotations

from typing import Mapping, Optional, Tuple

DIRECTION_INWARDS = "inwards"
DIRECTION_OUTWARDS = "outwards"
DIRECTION_STOPPED = "stopped"
DIRECTIONS = [DIRECTION_INWARDS, DIRECTION_OUTWARDS, DIRECTION_STOPPED]

# Used in cloud mode, where the group profile is not available.
DEFAULT_RECUPERATION_TIME = 65
DEFAULT_BYPASS_TIME = 1800

# A unit with reverse_flow runs its cycle this many seconds later.
REVERSE_FLOW_OFFSET = 5


def _durations(work_mode: str, profile: Mapping[str, int]) -> Optional[Tuple[int, int]]:
    """Return (intake, exhaust) seconds for the work mode."""
    if work_mode.startswith("IVentBypass"):
        time = profile.get("bypassTime") or DEFAULT_BYPASS_TIME
        return time, time
    if work_mode.startswith("IVentRecuperation"):
        level = work_mode[-1]
        return (
            profile.get(f"recuperation{level}TimeIn") or DEFAULT_RECUPERATION_TIME,
            profile.get(f"recuperation{level}TimeOut") or DEFAULT_RECUPERATION_TIME,
        )
    return None


def airflow_direction(
    *,
    work_mode: str,
    special_mode: str,
    bypass_rotation: str,
    changed_at: Optional[float],
    profile: Mapping[str, int],
    reverse_flow: bool,
    now: float,
    duration_in: Optional[int] = None,
    duration_out: Optional[int] = None,
) -> Tuple[Optional[str], Optional[int]]:
    """Return (direction, seconds until the next change)."""
    if special_mode in ("IVentSnooze", "IVentNight1", "IVentNight2"):
        return DIRECTION_STOPPED, None
    if work_mode == "IVentWorkOff" and special_mode in ("", "IVentSpecialOff"):
        return DIRECTION_STOPPED, None
    # The durations reported with the group state win over the profile.
    if duration_in and duration_out:
        durations: Optional[Tuple[int, int]] = (duration_in, duration_out)
    else:
        durations = _durations(work_mode, profile)
    if durations is None or not changed_at:
        return None, None

    time_in, time_out = durations
    offset = int(now) - int(changed_at) - (REVERSE_FLOW_OFFSET if reverse_flow else 0)
    place = offset % (time_in + time_out)
    first_half = place < time_in
    remaining = (time_in if first_half else time_in + time_out) - place
    reverse_rotation = (
        work_mode.startswith("IVentBypass") and bypass_rotation == "BypassReverse"
    )
    inwards = (first_half != reverse_flow) != reverse_rotation
    return (DIRECTION_INWARDS if inwards else DIRECTION_OUTWARDS), remaining
