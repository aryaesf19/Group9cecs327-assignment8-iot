from datetime import datetime, timedelta, timezone
import unittest

from db_source import (
    SOURCE_PEER_DATABASE,
    SOURCE_REPLICATED,
    DatabaseSourceError,
    Reading,
)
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


class CountingSource(FakeSource):
    """FakeSource that records how many times it was queried."""

    def __init__(self, readings):
        super().__init__(readings)
        self.calls = 0

    def fetch_readings(self, *args, **kwargs):
        self.calls += 1
        return super().fetch_readings(*args, **kwargs)


class PeerWithMetadata(FakeSource):
    """Peer database that also exposes DataNiz metadata."""

    def fetch_metadata(self):
        return [
            {
                "assetUid": "b-fridge",
                "customAttributes": {
                    "name": "fridge1",
                    "type": "DEVICE",
                    "children": [
                        {
                            "customAttributes": {
                                "name": "fridge1-moisture",
                                "type": "SENSOR",
                                "unit": "%",
                            }
                        }
                    ],
                },
            }
        ]


class UnavailableSource:
    """A peer database that cannot be reached."""

    def fetch_readings(self, *args, **kwargs):
        raise DatabaseSourceError("connection refused")


def make_reading(
    timestamp, sensor_name, value, device_id="device-1", house="House A", unit=""
):
    return Reading(
        timestamp=timestamp,
        sensor_name=sensor_name,
        value=value,
        device_id=device_id,
        device_name=device_id,
        house_name=house,
        database_name="fake",
        unit=unit,
    )


def two_house_setup(now, sharing_start, peer_source=None):
    """House A local data, plus House B data split at the sharing start time."""
    local_rows = [
        make_reading(now - timedelta(minutes=minutes), "moisture-sensor", 50, "a-fridge")
        for minutes in range(0, 120, 3)
    ]
    # House B readings replicated into the local database. One arrives
    # before the official sharing start and must be ignored.
    local_rows += [
        make_reading(now - timedelta(minutes=minutes), "fridge1-moisture", 70, "b-fridge")
        for minutes in range(0, 40, 3)
    ]
    peer_rows = [
        make_reading(now - timedelta(minutes=minutes), "fridge1-moisture", 70, "b-fridge")
        for minutes in range(0, 120, 3)
    ]
    service = QueryService(
        FakeSource(local_rows),
        peer_source=peer_source or CountingSource(peer_rows),
        sharing_start_time=sharing_start,
        peer_device_ids={"b-fridge"},
    )
    return service


def test_per_house_results_and_coverage():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    service = two_house_setup(now, sharing_start=now - timedelta(minutes=30))
    result = service.moisture_query(now)

    # Device names (from metadata, here the fallback ID) appear per house.
    assert "a-fridge" in result
    assert "b-fridge" in result

    assert "House A: 50.00% RH" in result
    assert "House B: 70.00% RH" in result
    assert "All fridges: 60.00% RH" in result
    assert "retrieved from House B's database" in result
    assert "INCOMPLETE" not in result


def test_no_double_counting_at_sharing_boundary():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    service = two_house_setup(now, sharing_start=now - timedelta(minutes=30))
    readings, _coverage = service._local_and_peer_readings(now - timedelta(hours=1), now)
    house_b_times = [r.timestamp for r in readings if r.house_name == "House B"]

    # Every House B timestamp appears exactly once: replicated after the
    # sharing start, from the peer database before it.
    assert len(house_b_times) == len(set(house_b_times))
    assert len(house_b_times) == 20


def test_window_after_sharing_does_not_query_peer():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    peer = CountingSource([])
    service = two_house_setup(now, sharing_start=now - timedelta(days=1), peer_source=peer)
    service._local_and_peer_readings(now - timedelta(hours=1), now)

    # The local replicated copy already covers this window.
    assert peer.calls == 0


def test_unavailable_peer_gives_partial_answer():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    service = two_house_setup(
        now,
        sharing_start=now - timedelta(minutes=30),
        peer_source=UnavailableSource(),
    )
    result = service.moisture_query(now)

    assert "INCOMPLETE" in result
    assert "connection refused" in result
    assert "House A: 50.00% RH" in result

    # With part of House B missing, the house comparison must be withheld.
    ammeter_rows = [
        make_reading(now - timedelta(minutes=minutes), "ammeter", 2, "a-fridge")
        for minutes in range(0, 120, 3)
    ] + [
        make_reading(now - timedelta(minutes=minutes), "fridge1-ammeter", 1, "b-fridge")
        for minutes in range(0, 30, 3)
    ]
    electricity_service = QueryService(
        FakeSource(ammeter_rows),
        peer_source=UnavailableSource(),
        sharing_start_time=now - timedelta(minutes=30),
        peer_device_ids={"b-fridge"},
    )
    electricity = electricity_service.electricity_query(now)
    assert "not reported" in electricity
    assert "Higher usage: House" not in electricity


def test_electricity_breakdown_per_device():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    rows = [
        make_reading(now - timedelta(minutes=minutes), "ammeter", 10, "fridge-a")
        for minutes in (6, 3)
    ] + [
        make_reading(now - timedelta(minutes=minutes), "dishwasher-ammeter", 5, "dish-a")
        for minutes in (6, 3)
    ]
    result = QueryService(FakeSource(rows)).electricity_query(now)

    # 10 A x 120 V x 0.05 h = 0.06 kWh; 5 A gives 0.03 kWh; house total 0.09.
    assert "House A: 0.09 kWh" in result
    assert "fridge-a: 0.06 kWh" in result
    assert "dish-a: 0.03 kWh" in result


def test_negative_current_uses_magnitude():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    rows = [
        make_reading(now - timedelta(minutes=6), "fridge1-ammeter", -10, "fridge-b"),
        make_reading(now - timedelta(minutes=3), "fridge1-ammeter", 10, "fridge-b"),
    ]
    # Must not crash on a negative reading, and must not cancel out to 0.
    result = QueryService(FakeSource(rows)).electricity_query(now)
    assert "fridge-b: 0.06 kWh" in result


def test_metadata_units_are_converted_before_comparing_houses():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    # House A reports flow in L/min; a dishwasher reporting gal/min must be
    # converted before averaging. 1 gal/min = 3.785 L/min.
    rows = [
        make_reading(now - timedelta(minutes=3), "water-consumption", 3.785411784,
                     "dish-a", unit="L/min"),
        make_reading(now - timedelta(minutes=3), "dishwasher-water-flow", 1.0,
                     "dish-b", unit="gal/min"),
    ]
    result = QueryService(FakeSource(rows)).water_query(now)

    # Both are 1 gal/min, so 60 gal per 60-minute cycle, after conversion.
    assert "All dishwashers: 60.00 gal" in result
    assert "L/min" in result and "gal/min" in result

    # Current reported in mA is converted to amps: 10,000 mA = 10 A.
    current_rows = [
        make_reading(now - timedelta(minutes=minutes), "ammeter", 10_000, "fridge-a",
                     unit="mA")
        for minutes in (6, 3)
    ]
    electricity = QueryService(FakeSource(current_rows)).electricity_query(now)
    assert "fridge-a: 0.06 kWh" in electricity


def test_replicated_rows_use_peer_metadata_names():
    now = datetime(2026, 11, 29, 5, 40, tzinfo=timezone.utc)
    service = two_house_setup(
        now,
        sharing_start=now - timedelta(days=1),
        peer_source=PeerWithMetadata([]),
    )
    result = service.moisture_query(now)

    # The replicated House B rows are in the local database, but their name
    # comes from House B's own metadata.
    assert "House B: 70.00% RH" in result
    assert "fridge1" in result
    assert "b-fridge" not in result.split("- past week")[0]


class QueryServiceTests(unittest.TestCase):
    """Expose every query-service regression check to unittest discovery."""

    def test_per_house_results_and_coverage(self):
        test_per_house_results_and_coverage()

    def test_no_double_counting_at_sharing_boundary(self):
        test_no_double_counting_at_sharing_boundary()

    def test_window_after_sharing_does_not_query_peer(self):
        test_window_after_sharing_does_not_query_peer()

    def test_unavailable_peer_gives_partial_answer(self):
        test_unavailable_peer_gives_partial_answer()

    def test_electricity_breakdown_per_device(self):
        test_electricity_breakdown_per_device()

    def test_negative_current_uses_magnitude(self):
        test_negative_current_uses_magnitude()

    def test_metadata_units_are_converted_before_comparing_houses(self):
        test_metadata_units_are_converted_before_comparing_houses()

    def test_replicated_rows_use_peer_metadata_names(self):
        test_replicated_rows_use_peer_metadata_names()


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

    test_per_house_results_and_coverage()
    test_no_double_counting_at_sharing_boundary()
    test_window_after_sharing_does_not_query_peer()
    test_unavailable_peer_gives_partial_answer()

    test_electricity_breakdown_per_device()
    test_negative_current_uses_magnitude()
    test_metadata_units_are_converted_before_comparing_houses()
    test_replicated_rows_use_peer_metadata_names()

    print("Query-service tests passed.")


if __name__ == "__main__":
    main()
