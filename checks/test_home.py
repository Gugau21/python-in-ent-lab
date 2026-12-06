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


class HomeModelTest(unittest.TestCase):
    def setUp(self):
        from home import Outdoor
        self.outdoor = Outdoor(temperature=6.0, humidity=80.0)

    def run_steps(self, room, steps):
        for _ in range(steps):
            room.step(self.outdoor)

    def test_closed_office_co2_rises(self):
        from home import Office
        office = Office()
        office.people = 1
        self.run_steps(office, 120)
        self.assertGreater(office.co2, 1200)

    def test_opening_window_drops_co2(self):
        from home import Office
        office = Office()
        office.co2 = 1600.0
        office.window = "open"
        self.run_steps(office, 30)
        self.assertLess(office.co2, 800)

    def test_cooking_raises_smoke_and_heat(self):
        from home import Kitchen
        kitchen = Kitchen()
        start = kitchen.temperature
        kitchen.cooking = True
        self.run_steps(kitchen, 30)
        self.assertGreater(kitchen.smoke, 4.0)
        self.assertGreater(kitchen.temperature, start + 1.0)

    def test_values_stay_physical(self):
        import random

        from home import Kitchen
        rng = random.Random(0)
        kitchen = Kitchen()
        for _ in range(600):
            kitchen.window = rng.choice(["closed", "ajar", "open"])
            kitchen.people = rng.randint(0, 4)
            kitchen.cooking = rng.random() < 0.3
            kitchen.hood = rng.random() < 0.3
            kitchen.step(self.outdoor)
            self.assertGreaterEqual(kitchen.co2, self.outdoor.co2 - 1)
            self.assertTrue(0 <= kitchen.humidity <= 100)
            self.assertGreaterEqual(kitchen.smoke, 0)

    def test_readings_pass_contract(self):
        from datetime import datetime, timezone
        import random

        from home import Balcony, Bedroom, Kitchen, Office
        instant = datetime(2026, 10, 5, 9, 0, tzinfo=timezone.utc)
        rng = random.Random(1)
        for room in (Office(), Bedroom(), Kitchen(), Balcony()):
            room.step(self.outdoor)
            readings = room.readings(instant, rng)
            self.assertEqual(len(readings), len(room.sensors))
            for reading in readings:
                self.assertEqual(parse_record(reading), reading)
        metrics = {s.metric for s in Balcony().sensors}
        self.assertEqual(metrics, {"temperature", "humidity", "co2", "pressure", "pm25"})
        self.assertIn("smoke", {s.metric for s in Kitchen().sensors})


if __name__ == "__main__":
    unittest.main()
