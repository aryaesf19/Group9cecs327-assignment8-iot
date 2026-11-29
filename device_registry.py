"""Normalize DataNiz metadata into a device-ID lookup registry."""

from dataclasses import dataclass


ID_FIELDS = (
    "parent_asset_uid",
    "device_id",
    "asset_uid",
    "device_uid",
    "uuid",
    "id",
)
NAME_FIELDS = ("device_name", "asset_name", "name", "device")
TYPE_FIELDS = ("device_type", "sensor_type", "type", "model")


def _normalized(row):
    return {str(key).replace("_", "").casefold(): value for key, value in row.items()}


def _first_value(row, field_names):
    values = _normalized(row)
    for field_name in field_names:
        value = values.get(field_name.replace("_", "").casefold())
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _infer_type(name):
    normalized_name = name.casefold()
    if "fridge" in normalized_name or "refrigerator" in normalized_name:
        return "refrigerator"
    if "dishwasher" in normalized_name:
        return "dishwasher"
    if "ammeter" in normalized_name or "current" in normalized_name:
        return "ammeter"
    return "unknown"


@dataclass(frozen=True)
class Device:
    device_id: str
    device_name: str
    device_type: str
    house_name: str
    database_name: str


def build_device_registry(metadata_rows, house_name, database_name=""):
    """Return an index for every ID alias found in DataNiz metadata.

    Each metadata row can use snake_case, camelCase, or simple field names.
    All IDs on a row point to the same Device so payload parent IDs can match
    metadata asset IDs. House ownership comes from the database being queried.
    """
    registry = {}

    for row in metadata_rows:
        if not isinstance(row, dict):
            continue
        nested = row.get("metadata") or row.get("payload") or row.get("data")
        if isinstance(nested, dict):
            row = {**nested, **row}

        ids = []
        for field_name in ID_FIELDS:
            value = _first_value(row, (field_name,))
            if value and value not in ids:
                ids.append(value)
        if not ids:
            continue

        name = _first_value(row, NAME_FIELDS) or ids[0]
        device_type = _first_value(row, TYPE_FIELDS) or _infer_type(name)
        device = Device(
            device_id=ids[0],
            device_name=name,
            device_type=device_type,
            house_name=house_name,
            database_name=database_name,
        )
        for device_id in ids:
            registry[device_id] = device

    return registry


def find_device(registry, device_id, house_name="", database_name=""):
    """Look up a device, returning a labeled fallback when metadata is absent."""
    device_id = str(device_id or "")
    if device_id in registry:
        return registry[device_id]
    return Device(
        device_id=device_id,
        device_name=device_id or "Unknown device",
        device_type=_infer_type(device_id),
        house_name=house_name,
        database_name=database_name,
    )
