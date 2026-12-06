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
        self.assertGreater(office.co2, 1000)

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


def _series(key: str, room: str, metric: str) -> list[tuple]:
    """(local datetime, value) pairs for one series of one scenario."""
    from datetime import datetime

    from scenarios import SCENARIOS
    scenario = SCENARIOS[key]
    zone = scenario.start.tzinfo
    return [(datetime.fromisoformat(r["time"]).astimezone(zone), r["value"])
            for minute in scenario.run() for r in minute
            if r["room"] == room and r["metric"] == metric]


def _at(series: list[tuple], clock: str) -> float:
    return next(v for t, v in series if t.strftime("%H:%M") == clock)


def _between(series: list[tuple], start: str, end: str) -> list[float]:
    return [v for t, v in series if start <= t.strftime("%H:%M") < end]


class ScenarioTest(unittest.TestCase):
    def test_same_seed_same_output(self):
        from scenarios import SCENARIOS
        scenario = SCENARIOS["office_day"]
        self.assertEqual(list(scenario.run()), list(scenario.run()))

    def test_comparison_pairs_share_span(self):
        from scenarios import COMPARISONS, SCENARIOS
        for first, second in COMPARISONS.values():
            a, b = SCENARIOS[first], SCENARIOS[second]
            self.assertEqual((a.start, a.minutes), (b.start, b.minutes))

    def test_office_day_story(self):
        co2 = _series("office_day", "office", "co2")
        self.assertGreater(max(_between(co2, "09:00", "15:00")), 1400)
        self.assertLess(_at(co2, "15:30"), 900)

    def test_bedroom_closed_worse_than_ajar(self):
        from statistics import fmean
        closed = fmean(_between(_series("bedroom_closed", "bedroom", "co2"), "02:00", "07:00"))
        ajar = fmean(_between(_series("bedroom_ajar", "bedroom", "co2"), "02:00", "07:00"))
        self.assertGreater(closed, 1400)
        self.assertLess(ajar, 1000)

    def test_kitchen_vent_clears_smoke(self):
        no_vent = _at(_series("kitchen_no_vent", "kitchen", "smoke"), "19:45")
        vent = _at(_series("kitchen_vent", "kitchen", "smoke"), "19:45")
        self.assertLess(vent, no_vent / 4)

    def test_weather_front_pressure_falls(self):
        pressure = _series("weather_front", "balcony", "pressure")
        self.assertGreater(_at(pressure, "07:00") - _at(pressure, "17:00"), 10)

    def test_every_event_lies_inside_its_scenario(self):
        from datetime import datetime, timedelta

        from scenarios import SCENARIOS
        for scenario in SCENARIOS.values():
            end = scenario.start + timedelta(minutes=scenario.minutes)
            for event in scenario.events_payload():
                self.assertTrue(scenario.start <= datetime.fromisoformat(event["time"]) < end,
                                (scenario.key, event))


class SimulatorTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_scenario_reads_back(self):
        from readers import read_csv
        from scenarios import SCENARIOS, load_events
        from simulate import write_scenario
        scenario = SCENARIOS["kitchen_vent"]
        path = self.dir / "kitchen_vent.csv"
        count = write_scenario(scenario, path)
        sensors = sum(len(room.sensors) for room in scenario.make_rooms())
        self.assertEqual(count, scenario.minutes * sensors)
        self.assertEqual(len(read_csv(path)), count)
        self.assertEqual(load_events(path), scenario.events_payload())

    def test_replay_reset_truncates(self):
        from readers import read_csv
        from scenarios import SCENARIOS
        from simulate import replay
        scenario = SCENARIOS["kitchen_vent"]
        path = self.dir / "live.csv"
        replay(scenario, path, speed=1e9, reset=True)
        first = len(read_csv(path))
        replay(scenario, path, speed=1e9, reset=True)
        self.assertEqual(len(read_csv(path)), first)

    SENSORS = 9  # kitchen_vent: kitchen (4) + balcony (5)

    def _resume_from(self, keep_lines: int, tail: str = "") -> None:
        """Cut a full replay to `keep_lines` lines (+ a partial tail), resume, compare."""
        from scenarios import SCENARIOS
        from simulate import replay, write_scenario
        scenario = SCENARIOS["kitchen_vent"]
        self.assertEqual(sum(len(r.sensors) for r in scenario.make_rooms()), self.SENSORS)
        full = self.dir / "full.csv"
        write_scenario(scenario, full)
        expected = full.read_text(encoding="utf-8")
        live = self.dir / "live.csv"
        lines = expected.splitlines(keepends=True)[:keep_lines]
        live.write_text("".join(lines) + tail, encoding="utf-8", newline="\n")
        replay(scenario, live, speed=1e9, reset=False)
        self.assertEqual(live.read_text(encoding="utf-8"), expected)

    def test_replay_resume_continues_after_whole_minutes(self):
        self._resume_from(1 + self.SENSORS * 40)  # header + 40 whole minutes

    def test_replay_resume_repairs_partial_minute_and_half_line(self):
        self._resume_from(1 + self.SENSORS * 40 + 2, tail="2026-10-05T14:42:00+00:00,kitch")

    def test_replay_resume_on_empty_file_writes_header(self):
        self._resume_from(0)

    def test_missing_events_file_is_empty(self):
        from scenarios import load_events
        self.assertEqual(load_events(self.dir / "nothing.csv"), [])


class DashboardDataTest(unittest.TestCase):
    def test_read_latest_keeps_last_good(self):
        import tempfile

        from app.data import read_latest
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.csv"
            path.write_text("time,room,sensor_id,metric,value,unit\n"
                            "2026-10-05T09:00:00+00:00,office,office-01,co2,612,ppm\n",
                            encoding="utf-8")
            memory: dict = {}
            records, error = read_latest(path, memory)
            self.assertIsNone(error)
            self.assertEqual(len(records), 1)
            with path.open("a", encoding="utf-8") as stream:
                stream.write("2026-10-05T09:01:00+00:00,office,office-01,co2,6")  # half a line
            again, error = read_latest(path, memory)
            self.assertEqual(again, records)
            self.assertIsNotNone(error)
            self.assertIn("live.csv", error or "")

    def test_cache_keeps_one_parse_per_file(self):
        import tempfile

        from app import data
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grow.csv"
            path.write_text("time,room,sensor_id,metric,value,unit\n", encoding="utf-8")
            memory: dict = {}
            for minute in range(5):
                with path.open("a", encoding="utf-8") as stream:
                    stream.write(f"2026-10-05T09:0{minute}:00+00:00,office,office-01,co2,600,ppm\n")
                records, _ = data.read_latest(path, memory)
                self.assertEqual(len(records), minute + 1)
            self.assertEqual(sum(1 for key in data._PARSED if key == str(path)), 1)
            self.assertEqual(len(data._PARSED), len(set(data._PARSED)))


class ComfortTest(unittest.TestCase):
    def test_vpd_tetens(self):
        from app.comfort import vpd_kpa
        # SVP(25 °C) = 3.168 kPa (Tetens); at 50 % RH half of it is missing.
        self.assertAlmostEqual(vpd_kpa(25.0, 50.0), 1.584, places=2)
        self.assertAlmostEqual(vpd_kpa(20.0, 100.0), 0.0)

    def test_band_names(self):
        from app.comfort import band_of
        self.assertEqual(band_of(0.5), "Damp / mould risk")
        self.assertEqual(band_of(1.2), "Comfort")
        self.assertEqual(band_of(2.5), "Too dry")

    def test_paired_readings_per_room(self):
        from app.comfort import paired
        from app.data import to_frame
        from scenarios import SCENARIOS
        records = [r for minute in SCENARIOS["kitchen_vent"].run() for r in minute]
        pairs = paired(to_frame(records))
        self.assertEqual(set(pairs["room"]), {"kitchen"})  # the balcony is outdoors
        self.assertEqual(len(pairs), SCENARIOS["kitchen_vent"].minutes)
        self.assertTrue(((pairs["vpd"] > 0) & (pairs["vpd"] < 4)).all())

    def test_every_scenario_measures_outdoors(self):
        from scenarios import SCENARIOS
        for scenario in SCENARIOS.values():
            self.assertIn("balcony", [room.name for room in scenario.make_rooms()], scenario.key)


if __name__ == "__main__":
    unittest.main()
