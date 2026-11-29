"""Environment-based configuration for the Assignment 8 query service."""

from dataclasses import dataclass
from datetime import datetime, timezone
import os
import re

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    # The application can still use normal environment variables.
    pass


IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _parse_timestamp(value):
    if not value:
        return None

    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


def _parse_device_ids(value):
    if not value:
        return frozenset()

    return frozenset(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class AppConfig:
    local_database_url: str | None
    peer_database_url: str | None
    local_house_name: str
    peer_house_name: str
    sharing_start_time: datetime | None
    voltage: float
    water_cycle_minutes: float
    max_reading_gap_minutes: float
    readings_table: str
    metadata_table: str
    peer_device_ids: frozenset[str]

    @classmethod
    def from_environment(cls):
        readings_table = os.getenv("READINGS_TABLE", "sensor_data_virtual")
        metadata_table = os.getenv("METADATA_TABLE", "sensor_data_metadata")

        for table_name in (readings_table, metadata_table):
            if not IDENTIFIER_PATTERN.fullmatch(table_name):
                raise ValueError(f"Invalid table identifier: {table_name}")

        return cls(
            local_database_url=os.getenv("LOCAL_DATABASE_URL"),
            peer_database_url=os.getenv("PEER_DATABASE_URL"),
            local_house_name=os.getenv("LOCAL_HOUSE_NAME", "House A"),
            peer_house_name=os.getenv("PEER_HOUSE_NAME", "House B"),
            sharing_start_time=_parse_timestamp(os.getenv("SHARING_START_TIME")),
            voltage=float(os.getenv("HOUSE_VOLTAGE", "120")),
            water_cycle_minutes=float(os.getenv("WATER_CYCLE_MINUTES", "60")),
            max_reading_gap_minutes=float(os.getenv("MAX_READING_GAP_MINUTES", "10")),
            readings_table=readings_table,
            metadata_table=metadata_table,
            peer_device_ids=_parse_device_ids(os.getenv("PEER_DEVICE_IDS")),
        )
