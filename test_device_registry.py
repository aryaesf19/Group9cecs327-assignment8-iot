import unittest

from device_registry import build_device_registry, find_device, infer_device_name


class DeviceRegistryTests(unittest.TestCase):
    def test_indexes_parent_and_asset_ids_to_same_device(self):
        registry = build_device_registry(
            [
                {
                    "parent_asset_uid": "parent-1",
                    "asset_uid": "asset-1",
                    "name": "fridge2",
                    "device_type": "refrigerator",
                }
            ],
            house_name="House B",
            database_name="peer database",
        )

        self.assertIs(registry["parent-1"], registry["asset-1"])
        self.assertEqual(registry["asset-1"].device_name, "fridge2")
        self.assertEqual(registry["asset-1"].device_type, "refrigerator")
        self.assertEqual(registry["asset-1"].house_name, "House B")
        self.assertEqual(registry["asset-1"].database_name, "peer database")

    def test_accepts_camel_case_metadata_and_infers_type_from_name(self):
        registry = build_device_registry(
            [{"deviceId": "dish-1", "deviceName": "dishwasher"}],
            house_name="House A",
        )

        self.assertEqual(registry["dish-1"].device_type, "dishwasher")

    def test_skips_rows_without_device_identifier(self):
        self.assertEqual(
            build_device_registry([{"name": "fridge1"}], house_name="House A"),
            {},
        )

    def test_reads_name_from_dataniz_custom_attributes(self):
        # Shape of a real DataNiz sensor_data_metadata row.
        registry = build_device_registry(
            [
                {
                    "id": 2,
                    "assetUid": "zxj-je9-nki-ay2",
                    "parentAssetUid": "",
                    "assetType": "Refrigerator",
                    "customAttributes": {
                        "name": "smart-dishwasher-1",
                        "type": "DEVICE",
                        "children": [],
                    },
                }
            ],
            house_name="House A",
        )

        device = registry["zxj-je9-nki-ay2"]
        self.assertEqual(device.device_name, "smart-dishwasher-1")
        # The name wins over a mistyped asset type.
        self.assertEqual(device.device_type, "dishwasher")

    def test_collects_sensor_units_from_boards(self):
        registry = build_device_registry(
            [
                {
                    "assetUid": "0zz-h6c-x3c-02f",
                    "customAttributes": {
                        "name": "smart-refrigerator-1",
                        "type": "DEVICE",
                        "children": [
                            {
                                "assetUid": "board-1",
                                "customAttributes": {
                                    "name": "refrigerator-wifi-board",
                                    "type": "BOARD",
                                    "children": [
                                        {
                                            "assetUid": "sensor-1",
                                            "customAttributes": {
                                                "name": "ammeter",
                                                "type": "SENSOR",
                                                "unit": "A",
                                            },
                                        }
                                    ],
                                },
                            }
                        ],
                    },
                }
            ],
            house_name="House A",
        )

        self.assertEqual(registry["0zz-h6c-x3c-02f"].sensor_units, {"ammeter": "A"})

    def test_unknown_device_gets_a_safe_fallback(self):
        device = find_device({}, "unknown-id", house_name="House A")
        self.assertEqual(device.device_name, "unknown-id")
        self.assertEqual(device.device_type, "unknown")
        self.assertEqual(device.house_name, "House A")

    def test_infers_name_from_data_niz_board_name(self):
        self.assertEqual(
            infer_device_name({"board_name": "refrigerator2-moisture-board"}),
            "refrigerator2",
        )

    def test_infers_name_from_data_niz_topic(self):
        self.assertEqual(
            infer_device_name({"topic": "student@example.com/fridge2/ammeter"}),
            "fridge2",
        )

    def test_explicit_payload_name_takes_precedence(self):
        self.assertEqual(
            infer_device_name(
                {"device_name": "kitchen fridge", "board_name": "fridge2-board"}
            ),
            "kitchen fridge",
        )


if __name__ == "__main__":
    unittest.main()
