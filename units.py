"""Unit conversions and Pacific-time formatting used by query_service."""

from datetime import datetime, timedelta, timezone
import math


LITERS_PER_US_GALLON = 3.785411784
# The assignment requires results in PST, so times use a fixed UTC-8 offset
# all year instead of switching to PDT in summer.
PACIFIC = timezone(timedelta(hours=-8), "PST")


def _non_negative(name, value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number")
    return value


# Unit spellings accepted from DataNiz metadata, mapped to a multiplier that
# converts the reading into the unit the calculations use.
_FLOW_TO_LITERS_PER_MINUTE = {
    "l/min": 1.0,
    "lpm": 1.0,
    "liters/min": 1.0,
    "ml/min": 0.001,
    "gal/min": LITERS_PER_US_GALLON,
    "gpm": LITERS_PER_US_GALLON,
}
_CURRENT_TO_AMPS = {
    "a": 1.0,
    "amp": 1.0,
    "amps": 1.0,
    "ma": 0.001,
}


def _normalize_unit(unit):
    return str(unit or "").strip().casefold().replace(" ", "")


def flow_to_liters_per_minute(value, unit):
    """Convert a flow reading to L/min using its metadata unit.

    An empty unit is treated as L/min, the unit DataNiz uses for its flow
    sensors. Unrecognized units raise ValueError instead of guessing.
    """
    normalized = _normalize_unit(unit) or "l/min"
    if normalized not in _FLOW_TO_LITERS_PER_MINUTE:
        raise ValueError(f"Unsupported water flow unit: {unit}")
    return float(value) * _FLOW_TO_LITERS_PER_MINUTE[normalized]


def current_to_amps(value, unit):
    """Convert a current reading to amperes using its metadata unit."""
    normalized = _normalize_unit(unit) or "a"
    if normalized not in _CURRENT_TO_AMPS:
        raise ValueError(f"Unsupported current unit: {unit}")
    return float(value) * _CURRENT_TO_AMPS[normalized]


def liters_to_gallons(liters):
    """Convert liters to U.S. gallons."""
    return _non_negative("liters", liters) / LITERS_PER_US_GALLON


def water_per_cycle_gallons(flow_liters_per_minute, cycle_minutes):
    """Estimate cycle volume from a flow rate and configured cycle duration."""
    flow = _non_negative("flow_liters_per_minute", flow_liters_per_minute)
    duration = _non_negative("cycle_minutes", cycle_minutes)
    return liters_to_gallons(flow * duration)


def amps_to_kwh(current_amps, voltage, duration_hours, power_factor=1.0):
    """Estimate kWh from current, voltage, duration, and power factor.

    The default power factor of 1.0 is an explicit approximation for this
    assignment; real AC energy may require a measured power factor.
    """
    amps = _non_negative("current_amps", current_amps)
    volts = _non_negative("voltage", voltage)
    hours = _non_negative("duration_hours", duration_hours)
    factor = _non_negative("power_factor", power_factor)
    if factor > 1:
        raise ValueError("power_factor must be between 0 and 1")
    return amps * volts * hours * factor / 1000


def format_pacific_timestamp(timestamp):
    """Format a timestamp in PST (UTC-8).

    Naive timestamps are interpreted as UTC, matching the database-reading
    normalization used by the data source.
    """
    if not isinstance(timestamp, datetime):
        raise TypeError("timestamp must be a datetime")
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(PACIFIC).strftime("%Y-%m-%d %I:%M:%S %p %Z")
