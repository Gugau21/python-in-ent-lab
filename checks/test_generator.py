"""Checks for the smart-home data generator (sensordata/ and generate.py).

Run with the other checks:  uv run python -m unittest discover -s checks -p "*.py" -v
"""
import csv
import itertools
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from readers import read_csv
from records import parse_record
from sensordata import COLUMNS, ROOMS, STREAMS, records, simulate, until, zone_for
from sensordata.catalog import pressure_tendency
from sensordata.cli import main, story_day_for
from sensordata.files import write_dataset
from sensordata.physics import vpd_kpa
from sensordata.stream import paced

CET = timezone(timedelta(hours=1))
STORY = date(2026, 12, 17)


def at(day: date, text: str) -> datetime:
    hours, minutes = map(int, text.split(":"))
    return datetime(day.year, day.month, day.day, hours, minutes, tzinfo=CET)


class CatalogTests(unittest.TestCase):
    def test_four_rooms_fourteen_streams_like_the_slides(self):
        self.assertEqual(list(ROOMS), ["office", "bedroom", "kitchen", "balcony"])
        self.assertEqual(len(STREAMS), 14)
        self.assertEqual([len(r.metrics) for r in ROOMS.values()], [3, 3, 4, 4])
        self.assertNotIn("co2", ROOMS["balcony"].metrics)
        self.assertEqual(ROOMS["kitchen"].metrics[-1], "smoke")

    def test_zones_give_the_status_words_of_slide_5(self):
        self.assertEqual(zone_for("co2", 1380).advice, "Open window soon")
        self.assertEqual(zone_for("co2", 2110).label, "Unacceptable")
        self.assertEqual((zone_for("pm25", 92).label, zone_for("pm25", 92).level), ("Bad", "act"))
        self.assertEqual(zone_for("pm25", 12.9).label, "Very good")
        self.assertEqual(zone_for("smoke", 7.1).label, "Warning")
        self.assertEqual(zone_for("smoke", 8.0).label, "Alarm")
        self.assertEqual(zone_for("humidity", 28).label, "Air too dry")
        self.assertEqual(zone_for("vpd", 1.90).label, "Too dry")
        self.assertEqual(zone_for("vpd", 0.65).label, "Too damp")
        self.assertEqual(pressure_tendency(-4.0).advice, "Rain likely")

    def test_outdoor_temperature_and_humidity_have_no_zone(self):
        self.assertIsNone(zone_for("temperature", 3.1, room="balcony"))
        self.assertIsNone(zone_for("humidity", 86, room="balcony"))
        self.assertEqual(zone_for("temperature", 22.6, room="office").label, "Comfortable")


class StreamTests(unittest.TestCase):
    START = datetime(2026, 3, 2, 9, 30, tzinfo=CET)

    def test_simulate_is_an_endless_lazy_generator(self):
        ticks = simulate(self.START, seed=1)
        first = list(itertools.islice(ticks, 3))
        self.assertEqual([t.time for t in first],
                         [self.START + timedelta(minutes=k) for k in range(3)])
        self.assertEqual(set(first[0].values), set(COLUMNS))
        # Still going 10 simulated days later: nothing ends the stream but the caller.
        later = next(itertools.islice(ticks, 14400, None))
        self.assertEqual(later.time, self.START + timedelta(minutes=14403))

    def test_same_seed_same_data_other_seed_other_data(self):
        def take(seed):
            return [t.values for t in itertools.islice(simulate(self.START, seed=seed), 600)]

        self.assertEqual(take(7), take(7))
        self.assertNotEqual(take(7), take(8))

    def test_start_must_have_a_timezone(self):
        with self.assertRaises(ValueError):
            next(simulate(datetime(2026, 3, 2, 9, 30)))

    def test_until_makes_it_finite(self):
        ticks = list(until(simulate(self.START), self.START + timedelta(hours=2)))
        self.assertEqual(len(ticks), 120)

    def test_records_follow_the_data_contract(self):
        ticks = itertools.islice(simulate(self.START), 30)
        rows = list(records(ticks))
        self.assertEqual(len(rows), 30 * 14)
        for row in rows:
            parsed = parse_record(row)  # raises on anything outside DATA_CONTRACT.md
            self.assertEqual(parsed["sensor_id"], ROOMS[row["room"]].sensor_id)

    def test_values_stay_physically_plausible_in_winter_and_summer(self):
        low = dict.fromkeys(COLUMNS, float("inf"))
        high = dict.fromkeys(COLUMNS, float("-inf"))
        for start in (datetime(2026, 1, 10, tzinfo=CET), datetime(2026, 7, 10, tzinfo=CET)):
            for tick in itertools.islice(simulate(start), 0, 12 * 1440, 10):
                for column, value in tick.values.items():
                    low[column] = min(low[column], value)
                    high[column] = max(high[column], value)
        for room in ("office", "bedroom", "kitchen"):
            self.assertGreater(low[f"{room}_temperature"], 10)
            self.assertLess(high[f"{room}_temperature"], 32)
            self.assertGreaterEqual(low[f"{room}_co2"], 380)
            self.assertLess(high[f"{room}_co2"], 3000)
        self.assertGreater(low["balcony_temperature"], -25)
        self.assertLess(high["balcony_temperature"], 38)
        self.assertGreater(low["balcony_pressure"], 975)
        self.assertLess(high["balcony_pressure"], 1045)
        self.assertGreaterEqual(low["balcony_pm25"], 0)
        self.assertLess(high["kitchen_smoke"], 8.0)  # burnt food, but never the alarm

    def test_paced_sleeps_only_for_the_live_part(self):
        clock = [0.0]
        naps = []

        def sleep(seconds):
            naps.append(round(seconds, 6))
            clock[0] += seconds

        live_from = self.START + timedelta(minutes=5)
        ticks = until(simulate(self.START), self.START + timedelta(minutes=8))
        out = list(paced(ticks, live_from, speed=60, sleep=sleep, monotonic=lambda: clock[0]))
        self.assertEqual(len(out), 8)
        self.assertEqual(naps, [1.0, 1.0])  # 60x: one simulated minute per second, after the first live tick


class StoryDayTests(unittest.TestCase):
    """The story day reproduces slides 8-11 of the presentation."""

    @classmethod
    def setUpClass(cls):
        start = at(STORY - timedelta(days=1), "00:00")
        ticks = until(simulate(start, seed=42, story_days=[STORY]), at(STORY, "23:59"))
        cls.ticks = list(ticks)
        cls.by_time = {t.time: t.values for t in cls.ticks}

    def value(self, text, column):
        return self.by_time[at(STORY, text)][column]

    def window(self, first, last, column):
        return [(t.time, t.values[column]) for t in self.ticks if at(STORY, first) <= t.time <= at(STORY, last)]

    def test_scenario_3_bedroom_co2_overnight(self):
        night = self.window("00:00", "07:29", "bedroom_co2")
        self.assertGreater(self.by_time[at(STORY, "00:00")]["bedroom_co2"], 1000)
        self.assertTrue(any(v > 2000 for t, v in night if t < at(STORY, "07:00")))
        self.assertTrue(1950 <= self.value("07:29", "bedroom_co2") <= 2250)
        self.assertLess(self.value("07:50", "bedroom_co2"), 1000)  # cleared in 20 minutes

    def test_scenario_4_office_co2_and_one_airing(self):
        self.assertLess(self.value("08:00", "office_co2"), 650)
        self.assertTrue(1300 <= self.value("11:59", "office_co2") <= 1600)
        self.assertLess(self.value("12:10", "office_co2"), 800)
        self.assertGreater(self.value("17:30", "office_co2"), 1000)  # climbs again

    def test_scenario_2_smoke_almost_sets_off_the_alarm(self):
        smoke = self.window("18:00", "19:00", "kitchen_smoke")
        peak_time, peak = max(smoke, key=lambda item: item[1])
        self.assertTrue(6.5 <= peak < 8.0, peak)
        self.assertTrue(at(STORY, "18:32") <= peak_time <= at(STORY, "18:36"), peak_time)
        crossing = next(t for t, v in smoke if v >= 4.0)
        self.assertTrue(at(STORY, "18:27") <= crossing <= at(STORY, "18:33"), crossing)
        self.assertLess(self.value("18:50", "kitchen_smoke"), 1.0)

    def test_scenario_1_smog_and_falling_pressure_at_20(self):
        pm = self.value("20:00", "balcony_pm25")
        self.assertEqual(zone_for("pm25", pm).label, "Bad")
        self.assertGreater(pm, self.value("16:00", "balcony_pm25"))
        pressure = self.value("20:00", "balcony_pressure")
        self.assertTrue(1001 <= pressure <= 1005, pressure)
        self.assertLessEqual(pressure - self.value("17:00", "balcony_pressure"), -3.0)

    def test_heated_bedroom_is_too_dry_in_the_evening(self):
        kpa = vpd_kpa(self.value("20:00", "bedroom_temperature"), self.value("20:00", "bedroom_humidity"))
        self.assertEqual(zone_for("vpd", kpa).label, "Too dry")

    def test_story_events_are_labelled(self):
        labels = {(e.time.strftime("%H:%M"), e.label) for t in self.ticks for e in t.events
                  if e.time.date() == STORY}
        for expected in (("07:30", "Window opened 07:30"), ("12:00", "Window open 10 min"),
                         ("18:20", "Frying starts"), ("18:36", "Hood on, window open")):
            self.assertIn(expected, labels)

    def test_auto_story_day_is_the_latest_day_whose_20_00_fits(self):
        start = at(date(2026, 12, 1), "00:00")
        self.assertEqual(story_day_for(start, at(STORY, "20:00"), "auto"), STORY)
        self.assertEqual(story_day_for(start, at(STORY, "19:59"), "auto"), STORY - timedelta(days=1))
        self.assertIsNone(story_day_for(at(STORY, "10:00"), at(STORY, "19:00"), "auto"))
        self.assertIsNone(story_day_for(start, at(STORY, "21:00"), "none"))


class FileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name) / "out"
        start = at(STORY, "00:00")
        ticks = until(simulate(start, story_days=[STORY]), start + timedelta(days=1))
        cls.rows = write_dataset(ticks, cls.folder, every=5, jsonl=True, metadata={"seed": 42})

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_file_is_written(self):
        names = {p.name for p in self.folder.iterdir()}
        self.assertEqual(names, {"readings.csv", "readings_wide.csv", "readings.jsonl", "events.csv",
                                 "latest.json", "metadata.json"})
        self.assertEqual(self.rows, 24 * 12)

    def test_long_csv_reads_with_the_lab_reader(self):
        readings = read_csv(self.folder / "readings.csv")
        self.assertEqual(len(readings), 24 * 12 * 14)
        self.assertEqual({r["metric"] for r in readings},
                         {"temperature", "humidity", "co2", "smoke", "pressure", "pm25"})

    def test_wide_csv_has_one_column_per_stream(self):
        with (self.folder / "readings_wide.csv").open(encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows[0], ["time", *COLUMNS])
        self.assertEqual(len(rows), 1 + 24 * 12)
        self.assertEqual(rows[1][0], "2026-12-17T00:00:00+01:00")

    def test_latest_json_has_values_and_status(self):
        latest = json.loads((self.folder / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(latest["time"], "2026-12-17T23:55:00+01:00")
        self.assertEqual(len(latest["streams"]), 14)
        pressure = next(s for s in latest["streams"] if s["metric"] == "pressure")
        self.assertIn("change_3h", pressure)
        self.assertEqual(set(latest["vpd"]), {"office", "bedroom", "kitchen"})

    def test_metadata_carries_the_catalog(self):
        meta = json.loads((self.folder / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["seed"], 42)
        self.assertEqual(len(meta["streams"]), 14)
        self.assertEqual(meta["zones"]["co2"][-1]["high"], None)  # infinity is written as null

    def test_pandas_loader(self):
        try:
            from sensordata import load
        except ImportError:
            self.skipTest("pandas is not installed: use `uv run`")
        wide = load.wide(self.folder)
        self.assertEqual(list(wide.columns), list(COLUMNS))
        self.assertEqual(str(wide.index.tz), "UTC+01:00")
        self.assertEqual(len(load.readings(self.folder)), 24 * 12 * 14)
        self.assertIn("Frying starts", set(load.events(self.folder)["label"]))
        self.assertEqual(len(load.latest(self.folder)), 14)
        self.assertEqual(list(load.latest_vpd(self.folder)["room"]), ["office", "bedroom", "kitchen"])
        self.assertIn("kitchen_vpd", load.with_vpd(wide).columns)
        change = load.pressure_change_3h(wide)
        self.assertTrue(change.iloc[:36].isna().all())  # nothing to compare with in the first 3 hours
        self.assertEqual(load.status("co2", 1380)["status"], "Ventilate")

    def test_command_line(self):
        out = Path(self.tmp.name) / "cli"
        code = main(["--days", "0.25", "--end", "2026-12-17T20:00", "--every", "15",
                     "--out", str(out), "--seed", "3"])
        self.assertEqual(code, 0)
        meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["story_day"], "2026-12-17")
        self.assertEqual(meta["start"], "2026-12-17T14:00:00+01:00")
        with (out / "readings_wide.csv").open(encoding="utf-8") as stream:
            self.assertEqual(sum(1 for _ in stream), 1 + 6 * 4)


if __name__ == "__main__":
    unittest.main()
