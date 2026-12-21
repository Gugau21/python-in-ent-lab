"""Checks for the smart-home data generator (generator/ and generate.py).

Run with the other checks:  uv run python -m unittest discover -s tests -p "*.py" -v
"""
import csv
import itertools
import json
import math
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from generator import COLUMNS, METRICS, ROOMS, STREAMS, records, simulate, until
from generator.cli import main, story_day_for
from generator.files import LONG_FIELDS, write_dataset
from generator.stream import paced

CET = timezone(timedelta(hours=1))
STORY = date(2026, 12, 17)


def at(day: date, text: str) -> datetime:
    hours, minutes = map(int, text.split(":"))
    return datetime(day.year, day.month, day.day, hours, minutes, tzinfo=CET)


def vpd_kpa(temp_c: float, rh_percent: float) -> float:
    """Vapour-pressure deficit (Tetens), only to check the story day's tuning."""
    return 0.6108 * math.exp(17.27 * temp_c / (temp_c + 237.3)) * (1.0 - rh_percent / 100.0)


class CatalogTests(unittest.TestCase):
    def test_four_rooms_fourteen_streams_like_the_slides(self):
        self.assertEqual(list(ROOMS), ["office", "bedroom", "kitchen", "balcony"])
        self.assertEqual(len(STREAMS), 14)
        self.assertEqual([len(r.metrics) for r in ROOMS.values()], [3, 3, 4, 4])
        self.assertNotIn("co2", ROOMS["balcony"].metrics)
        self.assertEqual(ROOMS["kitchen"].metrics[-1], "smoke")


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

    def test_records_have_the_data_contract_columns(self):
        ticks = itertools.islice(simulate(self.START), 30)
        rows = list(records(ticks))
        self.assertEqual(len(rows), 30 * 14)
        for row in rows:
            self.assertEqual(tuple(row), LONG_FIELDS)
            self.assertEqual(row["sensor_id"], ROOMS[row["room"]].sensor_id)
            self.assertEqual(row["unit"], METRICS[row["metric"]].unit)
            self.assertTrue(math.isfinite(row["value"]))
            self.assertIsNotNone(datetime.fromisoformat(row["time"]).utcoffset())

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
        self.assertTrue(75 <= pm < 110, pm)  # "Bad" on the Polish air quality index (slide 8)
        self.assertGreater(pm, self.value("16:00", "balcony_pm25"))
        pressure = self.value("20:00", "balcony_pressure")
        self.assertTrue(1001 <= pressure <= 1005, pressure)
        self.assertLessEqual(pressure - self.value("17:00", "balcony_pressure"), -3.0)

    def test_heated_bedroom_is_too_dry_in_the_evening(self):
        kpa = vpd_kpa(self.value("20:00", "bedroom_temperature"), self.value("20:00", "bedroom_humidity"))
        self.assertGreater(kpa, 1.8)  # above the 20-24 °C / 40-60 % comfort box (slide 12)

    def test_auto_story_day_is_the_latest_day_whose_20_00_fits(self):
        start = at(date(2026, 12, 1), "00:00")
        self.assertEqual(story_day_for(start, at(STORY, "20:00"), "auto"), STORY)
        self.assertEqual(story_day_for(start, at(STORY, "19:59"), "auto"), STORY - timedelta(days=1))
        self.assertIsNone(story_day_for(at(STORY, "10:00"), at(STORY, "19:00"), "auto"))
        self.assertIsNone(story_day_for(start, at(STORY, "21:00"), "none"))
        self.assertEqual(story_day_for(start, at(STORY, "08:10"), "demo"), STORY)

    def test_demo_story_morning_sequence(self):
        demo_day = date(2026, 12, 20)
        start = at(demo_day - timedelta(days=1), "00:00")
        ticks = list(until(simulate(start, seed=3411, story_days=[demo_day], story_kind="demo"),
                           at(demo_day, "09:15")))
        by_time = {t.time: t.values for t in ticks}
        val = lambda hhmm, col: by_time[at(demo_day, hhmm)][col]

        # 1) High bedroom CO2 at 08:10, then CO2 and temperature fall gradually after 08:16
        self.assertGreater(val("08:10", "bedroom_co2"), 2000)
        self.assertLess(val("08:34", "bedroom_co2"), 1000)
        self.assertLess(val("08:34", "bedroom_temperature"), val("08:10", "bedroom_temperature"))

        # 2) Cooking starts while bedroom is still airing, pushing smoke and kitchen CO2 up
        self.assertGreater(val("08:42", "kitchen_smoke"), 2.5)
        self.assertGreater(val("08:51", "kitchen_co2"), 1000)

        # 3) Bedroom drops below 18 C ("Too cold"), then recovers after closing window at 08:44
        self.assertLess(val("08:44", "bedroom_temperature"), 18.0)
        self.assertGreater(val("09:12", "bedroom_temperature"), 18.0)

        # 4) Kitchen nears smoke alarm (<8.0), then smoke and CO2 drop after 08:52 airing/hood
        smoke_window = [t.values["kitchen_smoke"] for t in ticks if at(demo_day, "08:25") <= t.time <= at(demo_day, "09:10")]
        self.assertTrue(6.5 <= max(smoke_window) < 8.0, max(smoke_window))
        self.assertLess(val("09:04", "kitchen_smoke"), 1.0)
        self.assertLess(val("09:04", "kitchen_co2"), val("08:51", "kitchen_co2") - 300)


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
        self.assertEqual(names, {"readings.csv", "readings_wide.csv", "readings.jsonl",
                                 "metadata.json"})
        self.assertEqual(self.rows, 24 * 12)

    def test_long_csv_has_one_reading_per_row(self):
        with (self.folder / "readings.csv").open(encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 24 * 12 * 14)
        self.assertEqual(tuple(rows[0]), LONG_FIELDS)
        self.assertEqual({r["metric"] for r in rows}, set(METRICS))

    def test_wide_csv_has_one_column_per_stream(self):
        with (self.folder / "readings_wide.csv").open(encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows[0], ["time", *COLUMNS])
        self.assertEqual(len(rows), 1 + 24 * 12)
        self.assertEqual(rows[1][0], "2026-12-17T00:00:00+01:00")

    def test_metadata_carries_the_catalog(self):
        meta = json.loads((self.folder / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["seed"], 42)
        self.assertEqual(len(meta["streams"]), 14)
        self.assertEqual(meta["metrics"]["pm25"]["unit"], "ug/m3")
        self.assertEqual(list(meta["rooms"]), list(ROOMS))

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
