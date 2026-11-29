from datetime import datetime, timedelta, timezone

from db_source import SOURCE_PEER_DATABASE, SOURCE_REPLICATED, Reading
from query_service import QueryService


class FakeSource:
    def __init__(self, readings):
        self.readings = readings

    def fetch_readings(
        self,
        start_time,
        end_time,
        device_ids=None,
        sensor_keywords=None,
    ):
        return [
            reading
            for reading in self.readings
            if start_time <= reading.timestamp < end_time
            and (not device_ids or reading.device_id in device_ids)
        ]


def make_reading(timestamp, sensor_name, value, device_id="device-1", house="House A"):
    return Reading(
        timestamp=timestamp,
        sensor_name=sensor_name,
        value=value,
        device_id=device_id,
        device_name=device_id,
        house_name=house,
        database_name="fake",
    )


def main():
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    readings = [
        make_reading(now - timedelta(minutes=6), "moisture-sensor", 40),
        make_reading(now - timedelta(minutes=3), "moisture-sensor", 60),
        make_reading(now - timedelta(minutes=6), "ammeter", 1),
        make_reading(now - timedelta(minutes=3), "ammeter", 1),
        make_reading(now - timedelta(minutes=6), "water-consumption", 2),
        make_reading(now - timedelta(minutes=3), "water-consumption", 4),
    ]

    service = QueryService(FakeSource(readings))
    moisture = service.moisture_query(now)
    water = service.water_query(now)
    electricity = service.electricity_query(now)

    assert "50.00% RH" in moisture
    assert "47.55 gal" in water
    assert "House comparison is incomplete" in electricity

    sharing_start = now - timedelta(minutes=5)
    local_rows = [
        make_reading(now - timedelta(minutes=9), "moisture-sensor", 40),
        make_reading(
            now - timedelta(minutes=3),
            "moisture-sensor",
            60,
            device_id="peer-device",
            house="House A",
        ),
    ]
    peer_rows = [
        make_reading(
            now - timedelta(minutes=9),
            "moisture-sensor",
            80,
            device_id="peer-device",
            house="House B",
        ),
        # A device that does not belong to the peer house must be ignored
        # when reading the peer database.
        make_reading(
            now - timedelta(minutes=8),
            "moisture-sensor",
            0,
            device_id="not-a-peer-device",
            house="House B",
        ),
    ]
    distributed = QueryService(
        FakeSource(local_rows),
        peer_source=FakeSource(peer_rows),
        sharing_start_time=sharing_start,
        peer_device_ids={"peer-device"},
    )
    distributed_moisture = distributed.moisture_query(now)
    assert "60.00% RH" in distributed_moisture

    # Each reading is tagged with where it came from.
    combined, _complete = distributed._local_and_peer_readings(
        now - timedelta(hours=1), now
    )
    sources = {(reading.device_id, reading.source) for reading in combined}
    assert ("peer-device", SOURCE_REPLICATED) in sources
    assert ("peer-device", SOURCE_PEER_DATABASE) in sources

    # Two readings 2 hours apart: the gap means the sensor was off, so it must
    # not be counted as 2 hours of electricity use. The 3-minute pair counts.
    gap_readings = [
        make_reading(now - timedelta(hours=3), "ammeter", 10),
        make_reading(now - timedelta(hours=1), "ammeter", 10),
        make_reading(now - timedelta(minutes=57), "ammeter", 10),
    ]
    house_kwh = QueryService._integrate_energy(gap_readings, 120, max_gap_hours=10 / 60)
    # Only the 3-minute interval counts: 10 A x 120 V x 0.05 h = 0.06 kWh.
    assert abs(house_kwh["House A"] - 0.06) < 1e-9

    print("Query-service tests passed.")


if __name__ == "__main__":
    main()
