import unittest

from datetime import datetime, timezone

from db_source import DataNizDatabase


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.query = None
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params):
        self.query = query
        self.params = params

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows):
        self.fake_cursor = FakeCursor(rows)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.fake_cursor


class DataNizDatabaseTests(unittest.TestCase):
    def _source(self, rows, metadata=None):
        source = DataNizDatabase(
            "postgresql://unused",
            "fake database",
            "House A",
        )
        connection = FakeConnection(rows)
        source._connect = lambda: connection
        source.fetch_metadata = lambda: metadata or []
        return source

    def test_fetch_readings_uses_topic_and_board_names_as_fallbacks(self):
        rows = [
            {
                "payload": {
                    "timestamp": 1790000000,
                    "topic": "mahdi@example.com/fridge2/ammeter",
                    "parent_asset_uid": "opaque-fridge-id",
                    "board_name": "fridge2-board",
                    "fridge2-ammeter": 2.3,
                },
                "time": datetime(2026, 10, 21, tzinfo=timezone.utc),
            },
            {
                "payload": {
                    "timestamp": 1790000001,
                    "topic": "arya@example.com/smart-home/telemetry",
                    "parent_asset_uid": "opaque-refrigerator-id",
                    "board_name": "refrigerator2-moisture-board",
                    "refrigerator2-moisture": 93.1,
                },
                "time": datetime(2026, 10, 21, tzinfo=timezone.utc),
            },
        ]
        start = datetime(2026, 10, 20, tzinfo=timezone.utc)
        end = datetime(2026, 10, 22, tzinfo=timezone.utc)

        readings = self._source(rows).fetch_readings(start, end)

        self.assertEqual([reading.device_name for reading in readings], ["fridge2", "refrigerator2"])
        self.assertEqual([reading.sensor_name for reading in readings], [
            "fridge2-ammeter",
            "refrigerator2-moisture",
        ])

    def test_metadata_name_takes_precedence_over_payload_inference(self):
        rows = [
            {
                "payload": {
                    "timestamp": 1790000000,
                    "topic": "mahdi@example.com/fridge2/ammeter",
                    "parent_asset_uid": "opaque-fridge-id",
                    "fridge2-ammeter": 2.3,
                },
                "time": datetime(2026, 10, 21, tzinfo=timezone.utc),
            }
        ]
        metadata = [
            {
                "parent_asset_uid": "opaque-fridge-id",
                "device_name": "Kitchen Fridge",
            }
        ]
        start = datetime(2026, 10, 20, tzinfo=timezone.utc)
        end = datetime(2026, 10, 22, tzinfo=timezone.utc)

        readings = self._source(rows, metadata).fetch_readings(start, end)

        self.assertEqual(readings[0].device_name, "Kitchen Fridge")


if __name__ == "__main__":
    unittest.main()
