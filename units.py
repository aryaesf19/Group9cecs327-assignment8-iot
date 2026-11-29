"""Unit conversions and Pacific-time formatting used by query_service."""

from datetime import datetime, timezone
import math
from zoneinfo import ZoneInfo


LITERS_PER_US_GALLON = 3.785411784
PACIFIC = ZoneInfo("America/Los_Angeles")


def _non_negative(name, value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number")
    return value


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
    """Format a timestamp in Pacific local time (PST or PDT as applicable).

    Naive timestamps are interpreted as UTC, matching the database-reading
    normalization used by the data source.
    """
    if not isinstance(timestamp, datetime):
        raise TypeError("timestamp must be a datetime")
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(PACIFIC).strftime("%Y-%m-%d %I:%M:%S %p %Z")
