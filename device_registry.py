"""Normalize DataNiz metadata into a device-ID lookup registry."""

from dataclasses import dataclass, field
import re


ID_FIELDS = (
    "parent_asset_uid",
    "device_id",
    "asset_uid",
    "device_uid",
    "uuid",
    "id",
)
NAME_FIELDS = ("device_name", "asset_name", "name", "device")
TYPE_FIELDS = ("device_type", "asset_type", "sensor_type", "type", "model")
PAYLOAD_NAME_PATTERN = re.compile(
    r"(?i)(?<![a-z0-9])(dishwasher|refrigerator|fridge)(?:[-_ ]?(\d+))?(?![a-z0-9])"
)

# DataNiz stores the device's own name, and its boards and sensors, inside the
# customAttributes JSON column rather than in a top-level name column.
ATTRIBUTE_FIELDS = ("customAttributes", "custom_attributes")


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


def infer_device_name(payload):
    """Infer common appliance names from DataNiz topic/board metadata.

    A reading's ``parent_asset_uid`` is an ID, not a display name. Some
    DataNiz metadata tables do not contain a matching device row, while the
    reading payload still includes names such as ``fridge2/ammeter`` in its
    topic or ``refrigerator2-moisture-board`` in its board_name.
    """
    if not isinstance(payload, dict):
        return ""

    explicit_name = _first_value(payload, ("device_name", "device", "name"))
    if explicit_name:
        return explicit_name

    candidates = [payload.get("topic", ""), payload.get("board_name", "")]
    candidates.extend(str(key) for key in payload)

    for candidate in candidates:
        match = PAYLOAD_NAME_PATTERN.search(str(candidate))
        if match:
            return match.group(1).casefold() + (match.group(2) or "")

    return ""


@dataclass(frozen=True)
class Device:
    device_id: str
    device_name: str
    device_type: str
    house_name: str
    database_name: str
    # Sensor name -> unit of measurement, read from DataNiz metadata.
    sensor_units: dict = field(default_factory=dict, compare=False)


def _sensor_units(attributes):
    """Walk device -> boards -> sensors and collect each sensor's unit."""
    units = {}
    stack = [attributes]

    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue

        details = node.get("customAttributes", node)
        if not isinstance(details, dict):
            continue

        if str(details.get("type", "")).upper() == "SENSOR" and details.get("name"):
            units[str(details["name"])] = str(details.get("unit") or "")

        stack.extend(details.get("children") or [])

    return units


def _custom_attributes(row):
    values = _normalized(row)
    for field_name in ATTRIBUTE_FIELDS:
        value = values.get(field_name.replace("_", "").casefold())
        if isinstance(value, dict):
            return value
    return {}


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

        attributes = _custom_attributes(row)
        name = (
            _first_value(row, NAME_FIELDS)
            or str(attributes.get("name") or "").strip()
            or ids[0]
        )
        # Prefer the type implied by the device name: a DataNiz asset type
        # can be mistyped (for example a dishwasher saved as "Refrigerator").
        device_type = _infer_type(name)
        if device_type == "unknown":
            device_type = _first_value(row, TYPE_FIELDS) or "unknown"
        device = Device(
            device_id=ids[0],
            device_name=name,
            device_type=device_type,
            house_name=house_name,
            database_name=database_name,
            sensor_units=_sensor_units(attributes),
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
