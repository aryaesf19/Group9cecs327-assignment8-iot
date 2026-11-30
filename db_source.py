"""Read DataNiz-generated data from one Neon/PostgreSQL database."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json

from device_registry import build_device_registry, find_device, infer_device_name


class DatabaseSourceError(RuntimeError):
    pass


# Where a reading was obtained, from the point of view of this server.
SOURCE_LOCAL = "local"              # this house's own device, local database
SOURCE_REPLICATED = "replicated"    # peer device, shared into the local database
SOURCE_PEER_DATABASE = "peer database"  # peer device, read from the peer's database


@dataclass(frozen=True)
class Reading:
    timestamp: datetime
    sensor_name: str
    value: float
    device_id: str
    device_name: str
    house_name: str
    database_name: str
    source: str = SOURCE_LOCAL
    device_type: str = "unknown"
    # Unit from DataNiz sensor metadata (for example "L/min" or "A"); empty
    # when the metadata does not list this sensor.
    unit: str = ""


PAYLOAD_METADATA_KEYS = {
    "timestamp",
    "topic",
    "parent_asset_uid",
    "asset_uid",
    "board_name",
    "device_id",
    "device_name",
    "device_type",
}


def _as_payload(value):
    if isinstance(value, dict):
        return value

    if isinstance(value, str):
        return json.loads(value)

    raise DatabaseSourceError(f"Unsupported payload type: {type(value).__name__}")


def _as_utc(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    if value is None:
        return None

    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


def _payload_timestamp(payload, database_time):
    raw_timestamp = payload.get("timestamp")

    if raw_timestamp is not None:
        try:
            return datetime.fromtimestamp(float(raw_timestamp), tz=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            pass

    return _as_utc(database_time)


def metadata_device_index(metadata_rows):
    """Keep the earlier ID-to-name helper as a view of the full registry."""
    registry = build_device_registry(metadata_rows, house_name="")
    return {device_id: device.device_name for device_id, device in registry.items()}


class DataNizDatabase:
    def __init__(
        self,
        database_url,
        database_name,
        house_name,
        readings_table="sensor_data_virtual",
        metadata_table="sensor_data_metadata",
    ):
        self.database_url = database_url
        self.database_name = database_name
        self.house_name = house_name
        self.readings_table = readings_table
        self.metadata_table = metadata_table

    def _connect(self):
        if not self.database_url:
            raise DatabaseSourceError(
                f"No database URL is configured for {self.database_name}."
            )

        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as error:
            raise DatabaseSourceError(
                "The PostgreSQL driver is not installed. Run: "
                "pip install -r requirements.txt"
            ) from error

        return psycopg.connect(self.database_url, row_factory=dict_row)

    def fetch_metadata(self):
        query = f"SELECT row_to_json(m) AS metadata FROM {self.metadata_table} AS m"

        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(query)
                    rows = cursor.fetchall()
        except Exception as error:
            raise DatabaseSourceError(
                f"Could not read {self.metadata_table} from {self.database_name}: {error}"
            ) from error

        metadata = []
        for row in rows:
            value = row["metadata"]
            if isinstance(value, str):
                value = json.loads(value)
            if isinstance(value, dict):
                metadata.append(value)

        return metadata

    def fetch_readings(
        self,
        start_time,
        end_time,
        device_ids=None,
        sensor_keywords=None,
    ):
        """Return readings in [start_time, end_time).

        When device_ids is given, only readings whose payload
        parent_asset_uid is in that set are returned. This is used when
        reading the teammate's original database, so only that house's own
        devices are pulled in.

        When sensor_keywords is given (for example ("moisture",)), only
        payloads mentioning one of those words are transferred. This keeps a
        30-day query from downloading every unrelated sensor reading.
        """
        query = f"""
            SELECT payload, time
            FROM {self.readings_table}
            WHERE time >= %s AND time < %s
        """
        params = [start_time, end_time]

        if device_ids:
            query += " AND payload->>'parent_asset_uid' = ANY(%s)"
            params.append(sorted(device_ids))

        if sensor_keywords:
            query += " AND payload::text ILIKE ANY(%s)"
            params.append([f"%{keyword}%" for keyword in sensor_keywords])

        query += " ORDER BY time ASC"

        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(query, params)
                    rows = cursor.fetchall()
        except Exception as error:
            raise DatabaseSourceError(
                f"Could not read {self.readings_table} from {self.database_name}: {error}"
            ) from error

        try:
            metadata_rows = self.fetch_metadata()
        except DatabaseSourceError:
            # Readings are still usable without names; devices then fall back
            # to their IDs instead of failing the whole query.
            metadata_rows = []

        device_registry = build_device_registry(
            metadata_rows,
            house_name=self.house_name,
            database_name=self.database_name,
        )

        readings = []

        for row in rows:
            payload = _as_payload(row["payload"])
            timestamp = _payload_timestamp(payload, row["time"])

            if timestamp is None:
                continue

            device_id = str(
                payload.get("parent_asset_uid")
                or payload.get("device_id")
                or payload.get("asset_uid")
                or ""
            )
            device = find_device(
                device_registry,
                device_id,
                house_name=self.house_name,
                database_name=self.database_name,
            )
            device_name = device.device_name
            if device_name in ("", device_id, device.device_id):
                device_name = infer_device_name(payload) or device_name

            for key, raw_value in payload.items():
                if str(key).casefold() in {
                    metadata_key.casefold() for metadata_key in PAYLOAD_METADATA_KEYS
                }:
                    continue

                try:
                    numeric_value = float(raw_value)
                except (TypeError, ValueError):
                    continue

                readings.append(
                    Reading(
                        timestamp=timestamp,
                        sensor_name=str(key),
                        value=numeric_value,
                        device_id=device_id,
                        device_name=device_name,
                        house_name=self.house_name,
                        database_name=self.database_name,
                        device_type=device.device_type,
                        unit=device.sensor_units.get(str(key), ""),
                    )
                )

        return readings
