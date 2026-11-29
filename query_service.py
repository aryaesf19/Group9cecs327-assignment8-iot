"""Assignment 8 query calculations and forward-only replication handling."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean
from zoneinfo import ZoneInfo

from db_source import DataNizDatabase, Reading


PACIFIC = ZoneInfo("America/Los_Angeles")


class QueryServiceError(RuntimeError):
    pass


def _window_start(now, duration):
    return now - duration


def _format_number(value, digits=2):
    return f"{value:.{digits}f}"


def _format_pacific(timestamp):
    return timestamp.astimezone(PACIFIC).strftime("%Y-%m-%d %I:%M:%S %p %Z")


def _contains(sensor_name, text):
    return text.casefold() in sensor_name.casefold()


def _average(values):
    return mean(values) if values else None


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

    def _local_and_peer_readings(self, start_time, end_time):
        local_rows = self.local_source.fetch_readings(start_time, end_time)

        if self.peer_source is None:
            return local_rows, False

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

        for reading in local_rows:
            if reading.device_id in self.peer_device_ids:
                if reading.timestamp >= self.sharing_start_time:
                    local_shared_rows_for_house_b.append(
                        Reading(
                            **{
                                **reading.__dict__,
                                "house_name": self.peer_house_name,
                                "replicated": True,
                            }
                        )
                    )
            else:
                local_rows_for_house_a.append(reading)

        peer_before_share_end = min(end_time, self.sharing_start_time)
        peer_rows_before_share = []

        if start_time < peer_before_share_end:
            # Only the teammate's own devices are read from their database,
            # so local devices are never counted twice or mislabeled.
            peer_rows_before_share = self.peer_source.fetch_readings(
                start_time,
                peer_before_share_end,
                device_ids=self.peer_device_ids,
            )

        combined = local_rows_for_house_a + local_shared_rows_for_house_b

        for reading in peer_rows_before_share:
            combined.append(
                Reading(
                    **{
                        **reading.__dict__,
                        "house_name": self.peer_house_name,
                        "replicated": False,
                    }
                )
            )

        return combined, True

    def _readings_for_window(self, now, duration):
        end_time = now
        start_time = _window_start(now, duration)
        return self._local_and_peer_readings(start_time, end_time)

    def moisture_query(self, now=None):
        now = now or datetime.now(timezone.utc)
        windows = (
            ("past hour", timedelta(hours=1)),
            ("past week", timedelta(days=7)),
            ("past month", timedelta(days=30)),
        )
        lines = ["Average refrigerator moisture (percent RH):"]

        for label, duration in windows:
            readings, complete = self._readings_for_window(now, duration)
            moisture_values = [
                reading.value
                for reading in readings
                if _contains(reading.sensor_name, "moisture")
                or _contains(reading.sensor_name, "humidity")
            ]

            if moisture_values:
                result = f"{_format_number(_average(moisture_values))}% RH"
                result += f" ({len(moisture_values)} readings)"
            else:
                result = "no matching readings"

            if not complete:
                result += " [local database only; peer sharing is not configured]"

            lines.append(f"- {label}: {result}")

        return "\n".join(lines)

    def water_query(self, now=None):
        now = now or datetime.now(timezone.utc)
        windows = (
            ("past hour", timedelta(hours=1)),
            ("past week", timedelta(days=7)),
            ("past month", timedelta(days=30)),
        )
        lines = [
            "Average dishwasher water consumption per configured cycle "
            f"({self.water_cycle_minutes:g} minutes, gallons):"
        ]

        for label, duration in windows:
            readings, complete = self._readings_for_window(now, duration)
            water_values_lpm = [
                reading.value
                for reading in readings
                if _contains(reading.sensor_name, "water")
            ]

            if water_values_lpm:
                # DataNiz reports this sensor as L/min. This explicit cycle
                # duration is documented and can be changed in configuration
                # once the team confirms the intended cycle assumption.
                liters = _average(water_values_lpm) * self.water_cycle_minutes
                gallons = liters * 0.2641720524
                result = f"{_format_number(gallons)} gal"
                result += f" ({len(water_values_lpm)} readings)"
            else:
                result = "no matching readings"

            if not complete:
                result += " [local database only; peer sharing is not configured]"

            lines.append(f"- {label}: {result}")

        return "\n".join(lines)

    @staticmethod
    def _integrate_energy(readings, voltage, max_gap_hours=None):
        grouped = defaultdict(list)

        for reading in readings:
            grouped[(reading.house_name, reading.device_id)].append(reading)

        house_kwh = defaultdict(float)

        for (house_name, _device_id), device_readings in grouped.items():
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
                # multiplied by voltage and elapsed time.
                average_amps = (first.value + second.value) / 2
                house_kwh[house_name] += average_amps * voltage * hours / 1000

        return house_kwh

    def electricity_query(self, now=None):
        now = now or datetime.now(timezone.utc)
        readings, complete = self._readings_for_window(now, timedelta(hours=24))
        ammeter_readings = [
            reading
            for reading in readings
            if _contains(reading.sensor_name, "ammeter")
            or _contains(reading.sensor_name, "current")
        ]
        house_kwh = self._integrate_energy(
            ammeter_readings, self.voltage, self.max_reading_gap_hours
        )

        if not house_kwh:
            return "No electricity readings were found for the past 24 hours."

        lines = [
            "Electricity usage for the past 24 hours "
            f"(estimated at {self.voltage:g} V):"
        ]

        for house_name in (self.local_house_name, self.peer_house_name):
            if house_name in house_kwh:
                lines.append(f"- {house_name}: {_format_number(house_kwh[house_name])} kWh")

        available_houses = list(house_kwh)

        if len(available_houses) >= 2:
            first, second = available_houses[:2]
            difference = abs(house_kwh[first] - house_kwh[second])
            higher = first if house_kwh[first] > house_kwh[second] else second
            lines.append(
                f"- Higher usage: {higher} by {_format_number(difference)} kWh"
            )
        else:
            lines.append(
                "- House comparison is incomplete until the peer database and sharing "
                "configuration are available."
            )

        if not complete:
            lines.append("- Status: local database only; peer sharing is not configured.")

        lines.append(f"- Query time: {_format_pacific(now)}")
        return "\n".join(lines)
