import unittest
from datetime import datetime, timezone

from units import (
    amps_to_kwh,
    format_pacific_timestamp,
    liters_to_gallons,
    water_per_cycle_gallons,
)


class UnitConversionTests(unittest.TestCase):
    def test_liters_to_us_gallons(self):
        self.assertAlmostEqual(liters_to_gallons(3.785411784), 1.0)

    def test_water_flow_to_cycle_gallons(self):
        self.assertAlmostEqual(
            water_per_cycle_gallons(2.0, 30.0),
            60.0 / 3.785411784,
        )

    def test_amps_to_kwh_at_configured_voltage(self):
        self.assertAlmostEqual(amps_to_kwh(1.0, 120.0, 1.0), 0.12)

    def test_amps_to_kwh_applies_power_factor(self):
        self.assertAlmostEqual(amps_to_kwh(1.0, 120.0, 1.0, 0.8), 0.096)

    def test_invalid_power_factor_is_rejected(self):
        with self.assertRaises(ValueError):
            amps_to_kwh(1.0, 120.0, 1.0, 1.1)

    def test_timestamp_formats_in_pacific_time(self):
        timestamp = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(
            format_pacific_timestamp(timestamp),
            "2025-12-31 04:00:00 PM PST",
        )

    def test_naive_timestamp_is_treated_as_utc(self):
        timestamp = datetime(2026, 1, 1, 0, 0)
        self.assertEqual(
            format_pacific_timestamp(timestamp),
            "2025-12-31 04:00:00 PM PST",
        )


if __name__ == "__main__":
    unittest.main()
