"""Assignment 8 query calculations and forward-only replication handling."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from statistics import mean

from db_source import (
    SOURCE_LOCAL,
    SOURCE_PEER_DATABASE,
    SOURCE_REPLICATED,
    DatabaseSourceError,
    DataNizDatabase,
)
from device_registry import build_device_registry
from reading_tree import ReadingTree
from units import (
    PACIFIC,
    amps_to_kwh,
    current_to_amps,
    flow_to_liters_per_minute,
    format_pacific_timestamp,
    water_per_cycle_gallons,
)


class QueryServiceError(RuntimeError):
    pass


SUMMARY_WINDOWS = (
    ("past hour", timedelta(hours=1)),
    ("past week", timedelta(days=7)),
    ("past month", timedelta(days=30)),
)

MOISTURE_KEYWORDS = ("moisture", "humidity")
WATER_KEYWORDS = ("water",)
ELECTRICITY_KEYWORDS = ("ammeter", "current")


def _format_number(value, digits=2):
    return f"{value:.{digits}f}"


def _format_pacific(timestamp):
    return format_pacific_timestamp(timestamp)


def _contains(sensor_name, text):
    return text.casefold() in sensor_name.casefold()


def _average(values):
    return mean(values) if values else None


def _device_names(readings):
    """Device names from DataNiz metadata (falling back to device IDs)."""
    names = {reading.device_name or reading.device_id for reading in readings}
    return ", ".join(sorted(names, key=str.casefold)) or "unknown device"


def _units_used(readings, house_names):
    """Describe the metadata unit each house's sensors reported in."""
    parts = []
    for house_name in house_names:
        units = sorted(
            {reading.unit or "unlisted" for reading in readings if reading.house_name == house_name}
        )
        if units:
            parts.append(f"{house_name} {', '.join(units)}")
    return "; ".join(parts) or "none"


def _source_counts(readings):
    """Count readings by where they came from (local, replicated, peer database)."""
    return Counter(reading.source for reading in readings)


def _format_short_pacific(timestamp):
    # %Z prints PST or PDT, whichever was in effect at that moment.
    return timestamp.astimezone(PACIFIC).strftime("%b %d %I:%M %p %Z")


def _format_sources(readings):
    counts = _source_counts(readings)
    parts = [
        f"{counts[source]} {source}"
        for source in (SOURCE_LOCAL, SOURCE_REPLICATED, SOURCE_PEER_DATABASE)
        if counts[source]
    ]
    return ", ".join(parts) if parts else "none"


@dataclass(frozen=True)
class Coverage:
    """What the fetched data can and cannot answer.

    The local database always holds this house's full history, but holds the
    peer house's data only from sharing_start onward (forward-only
    replication). Anything earlier must come from the peer database.
    """

    peer_configured: bool
    sharing_start: datetime | None = None
    peer_history_loaded: bool = False
    peer_error: str | None = None

    def needs_peer_history(self, window_start):
        return self.peer_configured and window_start < self.sharing_start

    def is_complete(self, window_start):
        if not self.peer_configured:
            return False
        if self.needs_peer_history(window_start):
            return self.peer_history_loaded
        return True

    def describe(self, window_start, peer_house_name):
        if not self.peer_configured:
            return "local house only (peer sharing is not configured)"

        shared_since = _format_short_pacific(self.sharing_start)

        if not self.needs_peer_history(window_start):
            return (
                f"complete; the window is after sharing began ({shared_since}), "
                f"so {peer_house_name} data comes from the local replicated copy"
            )

        if self.peer_history_loaded:
            return (
                f"complete; {peer_house_name} data before {shared_since} was "
                f"retrieved from {peer_house_name}'s database, and later data "
                "from the local replicated copy"
            )

        return (
            f"INCOMPLETE; {peer_house_name} data before {shared_since} is "
            f"missing because {peer_house_name}'s database could not be read "
            f"({self.peer_error})"
        )


class QueryService:
    def __init__(
        self,
        local_source,
        peer_source=None,
        local_house_name="House A",
        peer_house_name="House B",
        sharing_start_time=None,
        peer_device_ids=frozenset(),
        voltage=120.0,
        water_cycle_minutes=60.0,
        max_reading_gap_minutes=10.0,
    ):
        self.local_source = local_source
        self.peer_source = peer_source
        self.local_house_name = local_house_name
        self.peer_house_name = peer_house_name
        self.sharing_start_time = sharing_start_time
        self.peer_device_ids = set(peer_device_ids)
        self.voltage = voltage
        self.water_cycle_minutes = water_cycle_minutes
        self.max_reading_gap_hours = max_reading_gap_minutes / 60

    @classmethod
    def from_config(cls, config):
        local_source = DataNizDatabase(
            config.local_database_url,
            "local database",
            config.local_house_name,
            config.readings_table,
            config.metadata_table,
        )

        peer_source = None
        if config.peer_database_url:
            peer_source = DataNizDatabase(
                config.peer_database_url,
                "peer database",
                config.peer_house_name,
                config.readings_table,
                config.metadata_table,
            )

        return cls(
            local_source=local_source,
            peer_source=peer_source,
            local_house_name=config.local_house_name,
            peer_house_name=config.peer_house_name,
            sharing_start_time=config.sharing_start_time,
            peer_device_ids=config.peer_device_ids,
            voltage=config.voltage,
            water_cycle_minutes=config.water_cycle_minutes,
            max_reading_gap_minutes=config.max_reading_gap_minutes,
        )

    def _local_and_peer_readings(self, start_time, end_time, sensor_keywords=None):
        local_rows = self.local_source.fetch_readings(
            start_time,
            end_time,
            sensor_keywords=sensor_keywords,
        )

        if self.peer_source is None:
            return local_rows, Coverage(peer_configured=False)

        if self.sharing_start_time is None:
            raise QueryServiceError(
                "Peer database is configured, but SHARING_START_TIME is missing."
            )

        if not self.peer_device_ids:
            raise QueryServiceError(
                "Peer database is configured, but PEER_DEVICE_IDS is missing."
            )

        local_rows_for_house_a = []
        local_shared_rows_for_house_b = []

        peer_registry = self._peer_registry()

        for reading in local_rows:
            if reading.device_id in self.peer_device_ids:
                # Shared rows from before the sharing start time are ignored;
                # that period is read from the peer database instead, so
                # nothing is counted twice.
                if reading.timestamp >= self.sharing_start_time:
                    local_shared_rows_for_house_b.append(
                        self._label_with_peer_metadata(
                            replace(
                                reading,
                                house_name=self.peer_house_name,
                                source=SOURCE_REPLICATED,
                            ),
                            peer_registry,
                        )
                    )
            else:
                local_rows_for_house_a.append(
                    replace(reading, source=SOURCE_LOCAL)
                )

        peer_before_share_end = min(end_time, self.sharing_start_time)
        peer_rows_before_share = []
        peer_history_loaded = True
        peer_error = None

        if start_time < peer_before_share_end:
            # The local database cannot answer for the peer house before
            # sharing began, so that history is read from the peer database.
            # Only the teammate's own devices are read, so local devices are
            # never counted twice or mislabeled.
            try:
                peer_rows_before_share = self.peer_source.fetch_readings(
                    start_time,
                    peer_before_share_end,
                    device_ids=self.peer_device_ids,
                    sensor_keywords=sensor_keywords,
                )
            except DatabaseSourceError as error:
                # Answer with what is available and report the gap, rather
                # than failing the whole query.
                peer_history_loaded = False
                peer_error = str(error)

        combined = local_rows_for_house_a + local_shared_rows_for_house_b

        for reading in peer_rows_before_share:
            combined.append(
                replace(
                    reading,
                    house_name=self.peer_house_name,
                    source=SOURCE_PEER_DATABASE,
                )
            )

        coverage = Coverage(
            peer_configured=True,
            sharing_start=self.sharing_start_time,
            peer_history_loaded=peer_history_loaded,
            peer_error=peer_error,
        )
        return combined, coverage

    def _peer_registry(self):
        """Device names and units for the peer house, from the peer's metadata.

        Replicated readings sit in the local database, but the peer house's
        device metadata lives only in the peer database. If it cannot be
        read, replicated readings keep their device IDs.
        """
        fetch_metadata = getattr(self.peer_source, "fetch_metadata", None)
        if fetch_metadata is None:
            return {}

        try:
            return build_device_registry(
                fetch_metadata(),
                house_name=self.peer_house_name,
                database_name="peer database",
            )
        except DatabaseSourceError:
            return {}

    @staticmethod
    def _label_with_peer_metadata(reading, peer_registry):
        device = peer_registry.get(reading.device_id)
        if device is None:
            return reading

        return replace(
            reading,
            device_name=device.device_name,
            device_type=device.device_type,
            unit=device.sensor_units.get(reading.sensor_name, reading.unit),
        )

    def _load_tree(self, now, longest_window, sensor_keywords):
        """Fetch each source once for the longest window and index it by time.

        Shorter windows (past hour, past week) are answered with range
        searches on the tree instead of extra database round trips.
        """
        readings, coverage = self._local_and_peer_readings(
            now - longest_window,
            now,
            sensor_keywords,
        )
        return ReadingTree(readings), coverage

    def _house_names(self):
        return (self.local_house_name, self.peer_house_name)

    def _by_house(self, readings):
        grouped = defaultdict(list)
        for reading in readings:
            grouped[reading.house_name].append(reading)
        return grouped

    def _window_header(self, label, start, end):
        return (
            f"- {label} ({_format_short_pacific(start)} to "
            f"{_format_short_pacific(end)}):"
        )

    def _window_footer(self, readings, coverage, window_start):
        return [
            f"    Sources: {_format_sources(readings)}",
            f"    Coverage: {coverage.describe(window_start, self.peer_house_name)}",
        ]

    def moisture_query(self, now=None):
        now = now or datetime.now(timezone.utc)
        longest = max(duration for _label, duration in SUMMARY_WINDOWS)
        tree, coverage = self._load_tree(now, longest, MOISTURE_KEYWORDS)
        lines = ["Average refrigerator moisture (percent relative humidity):"]

        for label, duration in SUMMARY_WINDOWS:
            window_start = now - duration
            readings = [
                reading
                for reading in tree.range(window_start, now)
                if any(_contains(reading.sensor_name, word) for word in MOISTURE_KEYWORDS)
            ]
            by_house = self._by_house(readings)
            lines.append(self._window_header(label, window_start, now))

            for house_name in self._house_names():
                house_readings = by_house.get(house_name, [])
                values = [reading.value for reading in house_readings]
                if values:
                    lines.append(
                        f"    {house_name}: {_format_number(_average(values))}% RH "
                        f"({len(values)} readings; {_device_names(house_readings)})"
                    )
                else:
                    lines.append(f"    {house_name}: no readings")

            if readings:
                all_values = [reading.value for reading in readings]
                lines.append(
                    f"    All fridges: {_format_number(_average(all_values))}% RH"
                )

            lines.extend(self._window_footer(readings, coverage, window_start))

        return "\n".join(lines)

    def _gallons_per_cycle(self, flow_values_lpm):
        # DataNiz reports this sensor as L/min. A cycle is a configurable,
        # documented window (default 60 minutes): average flow rate x cycle
        # length, converted to U.S. gallons. Averaging the flow rate keeps the
        # result correct for both 1-minute and 3-minute reporting intervals.
        return water_per_cycle_gallons(
            _average(flow_values_lpm),
            self.water_cycle_minutes,
        )

    def water_query(self, now=None):
        now = now or datetime.now(timezone.utc)
        longest = max(duration for _label, duration in SUMMARY_WINDOWS)
        tree, coverage = self._load_tree(now, longest, WATER_KEYWORDS)
        water_readings = [
            reading for reading in tree if _contains(reading.sensor_name, "water")
        ]
        lines = [
            "Average dishwasher water consumption per cycle "
            f"(gallons; cycle = {self.water_cycle_minutes:g} minutes):",
            "Sensor units from DataNiz metadata: "
            f"{_units_used(water_readings, self._house_names())}",
        ]

        for label, duration in SUMMARY_WINDOWS:
            window_start = now - duration
            readings = [
                reading
                for reading in tree.range(window_start, now)
                if _contains(reading.sensor_name, "water")
            ]
            by_house = self._by_house(readings)
            lines.append(self._window_header(label, window_start, now))

            for house_name in self._house_names():
                house_readings = by_house.get(house_name, [])
                # Each house's flow sensor may report in a different unit;
                # normalize to L/min using the unit from DataNiz metadata.
                values = [
                    flow_to_liters_per_minute(reading.value, reading.unit)
                    for reading in house_readings
                ]
                if values:
                    lines.append(
                        f"    {house_name}: "
                        f"{_format_number(self._gallons_per_cycle(values))} gal "
                        f"({len(values)} readings; {_device_names(house_readings)})"
                    )
                else:
                    lines.append(f"    {house_name}: no readings")

            if readings:
                all_values = [
                    flow_to_liters_per_minute(reading.value, reading.unit)
                    for reading in readings
                ]
                lines.append(
                    "    All dishwashers: "
                    f"{_format_number(self._gallons_per_cycle(all_values))} gal"
                )

            lines.extend(self._window_footer(readings, coverage, window_start))

        return "\n".join(lines)

    @staticmethod
    def _integrate_device_energy(readings, voltage, max_gap_hours=None):
        """Return kWh per (house, device ID) using trapezoidal integration."""
        grouped = defaultdict(list)

        for reading in readings:
            grouped[(reading.house_name, reading.device_id)].append(reading)

        device_kwh = defaultdict(float)

        for key, device_readings in grouped.items():
            device_readings.sort(key=lambda item: item.timestamp)

            for first, second in zip(device_readings, device_readings[1:]):
                hours = (second.timestamp - first.timestamp).total_seconds() / 3600

                if hours <= 0:
                    continue

                # A long gap means the sensor was off or no data arrived.
                # Counting it would assume the appliance ran the whole time.
                if max_gap_hours is not None and hours > max_gap_hours:
                    continue

                # Trapezoidal integration: average current over the interval
                # multiplied by voltage and elapsed time. Some sensors are
                # configured with a -20 A to 20 A range; the sign only gives
                # the direction of AC current flow, so the magnitude is used
                # for energy.
                first_amps = abs(current_to_amps(first.value, first.unit))
                second_amps = abs(current_to_amps(second.value, second.unit))
                average_amps = (first_amps + second_amps) / 2
                device_kwh[key] += amps_to_kwh(average_amps, voltage, hours)

        return device_kwh

    @classmethod
    def _integrate_energy(cls, readings, voltage, max_gap_hours=None):
        """Return total kWh per house."""
        house_kwh = defaultdict(float)
        device_kwh = cls._integrate_device_energy(readings, voltage, max_gap_hours)

        for (house_name, _device_id), kwh in device_kwh.items():
            house_kwh[house_name] += kwh

        return house_kwh

    def electricity_query(self, now=None):
        now = now or datetime.now(timezone.utc)
        window_start = now - timedelta(hours=24)
        tree, coverage = self._load_tree(now, timedelta(hours=24), ELECTRICITY_KEYWORDS)
        ammeter_readings = [
            reading
            for reading in tree.range(window_start, now)
            if any(_contains(reading.sensor_name, word) for word in ELECTRICITY_KEYWORDS)
        ]
        device_kwh = self._integrate_device_energy(
            ammeter_readings, self.voltage, self.max_reading_gap_hours
        )
        house_kwh = defaultdict(float)
        for (house_name, _device_id), kwh in device_kwh.items():
            house_kwh[house_name] += kwh

        if not house_kwh:
            return "No electricity readings were found for the past 24 hours."

        by_house = self._by_house(ammeter_readings)
        lines = [
            "Electricity usage for the past 24 hours "
            f"({_format_short_pacific(window_start)} to "
            f"{_format_short_pacific(now)}, estimated at {self.voltage:g} V):"
        ]

        device_names = {
            reading.device_id: reading.device_name or reading.device_id
            for reading in ammeter_readings
        }

        for house_name in self._house_names():
            if house_name not in house_kwh:
                continue

            lines.append(
                f"- {house_name}: {_format_number(house_kwh[house_name])} kWh "
                f"({len(by_house[house_name])} current readings)"
            )

            # Per-device breakdown: device ownership decides the house, and
            # DataNiz metadata supplies the device names.
            house_devices = sorted(
                (
                    (device_names.get(device_id, device_id), kwh)
                    for (owner, device_id), kwh in device_kwh.items()
                    if owner == house_name
                ),
                key=lambda item: item[0].casefold(),
            )
            for name, kwh in house_devices:
                lines.append(f"    {name}: {_format_number(kwh)} kWh")

        if not coverage.is_complete(window_start) and coverage.peer_configured:
            lines.append(
                "- Higher usage: not reported, because "
                f"{self.peer_house_name}'s data for this window is incomplete."
            )
        elif all(house_name in house_kwh for house_name in self._house_names()):
            local_kwh = house_kwh[self.local_house_name]
            peer_kwh = house_kwh[self.peer_house_name]
            higher = self.local_house_name if local_kwh >= peer_kwh else self.peer_house_name
            lines.append(
                f"- Higher usage: {higher} by {_format_number(abs(local_kwh - peer_kwh))} kWh"
            )
        else:
            lines.append(
                "- House comparison is incomplete until the peer database and sharing "
                "configuration are available."
            )

        lines.append(
            "- Sensor units from DataNiz metadata: "
            f"{_units_used(ammeter_readings, self._house_names())}"
        )
        lines.append(f"- Sources: {_format_sources(ammeter_readings)}")
        lines.append(
            f"- Coverage: {coverage.describe(window_start, self.peer_house_name)}"
        )
        lines.append(f"- Query time: {_format_pacific(now)}")
        return "\n".join(lines)
