"""Checks for the home model, scenarios, simulator and dashboard data helpers."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from records import parse_record  # noqa: E402


def _row(metric: str, unit: str, value: str = "1.0") -> dict:
    return {"time": "2026-10-05T09:00:00+03:00", "room": "office", "sensor_id": "office-01",
            "metric": metric, "value": value, "unit": unit}


class NewMetricsTest(unittest.TestCase):
    def test_new_metrics_accepted(self):
        for metric, unit in (("co2", "ppm"), ("smoke", "% obs/m"), ("pm25", "µg/m³")):
            with self.subTest(metric=metric):
                self.assertEqual(parse_record(_row(metric, unit))["unit"], unit)

    def test_new_metric_wrong_unit_rejected(self):
        with self.assertRaises(ValueError):
            parse_record(_row("co2", "%"))


if __name__ == "__main__":
    unittest.main()
