"""Checks for viz/: the rules, the pipeline stages, the graphics and the story-day scenarios.

Run with the other checks:  uv run python -m unittest discover -s tests -p "*.py" -v
"""
import math
import pickle
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from generator import simulate, until
from generator.files import DatasetWriter, catalog_as_dict, write_dataset, write_json_atomic
from reader import BadDataError
from viz import (
    ACT, ATTENTION, CO2_ZONES, OK, PM25_ZONES, build_dataset, classify, clean, format_value, humidity_at_vpd,
    latest, live_tiles, load, metric_timeline, pipe, refresh, room_plan, room_timelines, smoke_zones, status_for,
    story_scenarios, to_frames, vpd_chart, vpd_kpa, window, worst_level, zones_for,
)

CET = timezone(timedelta(hours=1))
STORY = date(2026, 12, 17)  # the same story day and seed as tests/test_generator.py
NNBSP = "\u202f"            # thousands separator of format_value


def at(day: date, text: str) -> datetime:
    hours, minutes = map(int, text.split(":"))
    return datetime(day.year, day.month, day.day, hours, minutes, tzinfo=CET)


class PipeTests(unittest.TestCase):
    def test_stages_run_left_to_right(self):
        self.assertEqual(pipe(2, lambda x: x + 1, lambda x: x * 10), 30)
        self.assertEqual(pipe(5), 5)


class RulesTests(unittest.TestCase):
    def test_zone_boundaries_follow_the_slides(self):
        def label(value, zones):
            return classify(value, zones).label

        self.assertEqual(label(12.9, PM25_ZONES), "Very good")
        self.assertEqual(label(13, PM25_ZONES), "Good")         # low edge inclusive
        self.assertEqual(label(92, PM25_ZONES), "Bad")
        self.assertEqual(label(500, PM25_ZONES), "Very bad")
        self.assertEqual(label(999, CO2_ZONES), "Fine")
        self.assertEqual(label(1000, CO2_ZONES), "Ventilate")
        self.assertEqual(label(2000, CO2_ZONES), "Unacceptable")
        self.assertEqual(label(3.99, smoke_zones()), "Normal")
        self.assertEqual(label(4.0, smoke_zones()), "Warning")  # half the alarm level
        self.assertEqual(label(8.0, smoke_zones()), "Alarm")
        self.assertEqual(label(5.0, smoke_zones(alarm=12.0)), "Normal")
        self.assertEqual(label(-5, zones_for("temperature")), "Too cold")

    def test_which_metrics_have_bands(self):
        self.assertEqual(zones_for("humidity"), ())
        self.assertEqual(zones_for("pressure"), ())
        self.assertEqual(zones_for("temperature", outdoor=True), ())
        self.assertIsNone(classify(50, ()))
        self.assertEqual([z.label for z in zones_for("temperature")], ["Too cold", "Comfortable", "Too warm"])

    def test_statuses(self):
        self.assertEqual(status_for("pm25", 92).level, ACT)
        self.assertEqual(status_for("pm25", 92).advice, "Stay inside")
        self.assertEqual(status_for("co2", 1380).advice, "Open window soon")
        self.assertEqual(status_for("smoke", 0.3).label, "Normal")
        self.assertEqual(status_for("temperature", 22.6).label, "Comfortable")
        self.assertEqual(status_for("pressure", 1003, change_3h=-3.0).label, "Falling quickly")
        self.assertEqual(status_for("pressure", 1003, change_3h=-2.9).level, OK)
        self.assertIsNone(status_for("pressure", 1003))  # no 3-hour history yet
        self.assertEqual(status_for("humidity", 28, temperature=22.0).label, "Air too dry")
        self.assertEqual(status_for("humidity", 80, temperature=22.0).label, "Air too damp")
        self.assertEqual(status_for("humidity", 45, temperature=22.6).level, OK)
        self.assertIsNone(status_for("humidity", 86, outdoor=True, temperature=3.1))
        self.assertIsNone(status_for("temperature", 3.1, outdoor=True))

    def test_vpd_and_its_inverse(self):
        self.assertAlmostEqual(vpd_kpa(22.0, 28.0), 1.90, places=2)  # the bedroom on slide 12
        self.assertAlmostEqual(vpd_kpa(25.0, 100.0), 0.0)
        self.assertAlmostEqual(humidity_at_vpd(22.0, vpd_kpa(22.0, 28.0)), 28.0)

    def test_values_are_printed_like_the_slides(self):
        self.assertEqual(format_value("co2", 1380), f"1{NNBSP}380")
        self.assertEqual(format_value("pressure", 1003.04), f"1{NNBSP}003")
        self.assertEqual(format_value("temperature", 22.64), "22.6")
        self.assertEqual(format_value("smoke", -0.01), "0.0")

    def test_worst_level(self):
        self.assertEqual(worst_level([OK, ACT, ATTENTION]), ACT)
        self.assertEqual(worst_level([]), OK)


class PipelineTests(unittest.TestCase):
    """The stages on a small hand-written folder: order, duplicates, timezone, windows."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)
        (self.folder / "metadata.json").write_text('{"seed": 1}', encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, *rows):
        text = "time,room,sensor_id,metric,value,unit\n" + "".join(r + "\n" for r in rows)
        (self.folder / "readings.csv").write_text(text, encoding="utf-8")

    def test_clean_sorts_drops_duplicates_and_keeps_local_time(self):
        self.write(
            "2026-12-20T18:35:00+01:00,kitchen,station-kitchen,smoke,6.9,%obs/m",
            "2026-12-20T18:34:00+01:00,kitchen,station-kitchen,smoke,7.0,%obs/m",
            "2026-12-20T18:34:00+01:00,kitchen,station-kitchen,smoke,7.12,%obs/m",
            "2026-12-20T17:34:00Z,kitchen,station-kitchen,co2,800,ppm",
        )
        ds = pipe(self.folder, load, to_frames, clean)
        times = [t.strftime("%H:%M%z") for t in ds.readings["time"]]
        self.assertEqual(times, ["18:34+0100", "18:34+0100", "18:35+0100"])  # 17:34Z is 18:34 in the flat
        self.assertEqual(ds.series("kitchen", "smoke").tolist(), [7.12, 6.9])  # the later duplicate wins
        self.assertEqual(ds.streams, [("kitchen", "smoke"), ("kitchen", "co2")])  # no streams in metadata
        self.assertEqual(ds.room("kitchen")["label"], "Kitchen")
        self.assertEqual(ds.metric("co2")["display_unit"], "ppm")
        self.assertTrue(ds.events.empty)  # no events.csv
        self.assertTrue(ds.series("office", "co2").empty)

    def test_window_keeps_a_stretch_of_time(self):
        self.write(*(f"2026-12-20T18:{m:02d}:00+01:00,kitchen,station-kitchen,smoke,0.1,%obs/m"
                     for m in range(10)))
        ds = build_dataset(self.folder)
        self.assertEqual(len(pipe(ds, window(last=timedelta(minutes=2))).readings), 3)  # 18:07-18:09
        self.assertEqual(len(pipe(ds, window("2026-12-20T18:02", "2026-12-20T18:04")).readings), 3)  # naive = local
        self.assertEqual(len(pipe(ds, window(start=at(date(2026, 12, 20), "18:08"))).readings), 2)

    def test_missing_files_and_bad_rows(self):
        with self.assertRaises(FileNotFoundError):
            load(self.folder)
        self.write("2026-12-20T18:34:00+01:00,kitchen,station-kitchen,smoke,high,%obs/m")
        with self.assertRaises(BadDataError):
            load(self.folder)


class RefreshTests(unittest.TestCase):
    """Live mode: `refresh` adds what the generator appends, and ends where a fresh build would."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def assertSameData(self, ds, expected):
        pd.testing.assert_frame_equal(ds.readings, expected.readings)
        pd.testing.assert_frame_equal(ds.events, expected.events)
        self.assertEqual(ds.metadata, expected.metadata)

    def test_refresh_follows_a_live_generator(self):
        start = at(STORY, "18:00")
        ticks = until(simulate(start, seed=42, story_days=[STORY]), at(STORY, "19:00"))
        write_json_atomic(self.folder / "metadata.json", {"seed": 42, **catalog_as_dict()})
        with DatasetWriter(self.folder) as writer:
            for _ in range(20):
                writer.write(next(ticks))
            writer.flush()
            ds = build_dataset(self.folder)
            self.assertIs(refresh(ds), ds)  # nothing new: the same Dataset back
            for size in (1, 7, 32):  # live minutes arrive one or a few at a time
                for _ in range(size):
                    writer.write(next(ticks))
                writer.flush()
                ds = refresh(ds)
        self.assertEqual(ds.last, at(STORY, "18:59"))
        self.assertIn("burning", set(ds.events["kind"]))  # an event written live
        fresh = build_dataset(self.folder)
        self.assertSameData(ds, fresh)
        self.assertEqual(ds.readings["room"].dtype, fresh.readings["room"].dtype)  # still categories
        self.assertEqual(live_tiles(ds), live_tiles(fresh))

    def write(self, *rows, seed=1):
        (self.folder / "metadata.json").write_text(f'{{"seed": {seed}}}', encoding="utf-8")
        text = "time,room,sensor_id,metric,value,unit\n" + "".join(r + "\n" for r in rows)
        (self.folder / "readings.csv").write_text(text, encoding="utf-8")

    def row(self, minute, value=0.1, metric="smoke"):
        unit = {"smoke": "%obs/m", "co2": "ppm"}[metric]
        return f"2026-12-20T18:{minute:02d}:00+01:00,kitchen,station-kitchen,{metric},{value},{unit}"

    def test_rows_that_reach_back_in_time_are_sorted_in(self):
        self.write(self.row(5), self.row(6))
        ds = build_dataset(self.folder)
        self.write(self.row(5), self.row(6), self.row(7), self.row(1), self.row(6, 0.9), self.row(3, 800, "co2"))
        ds = refresh(ds)
        self.assertSameData(ds, build_dataset(self.folder))
        self.assertEqual(ds.series("kitchen", "smoke").tolist(), [0.1, 0.1, 0.9, 0.1])  # 18:01, :05, :06 (later wins), :07
        self.assertEqual(ds.streams, [("kitchen", "smoke"), ("kitchen", "co2")])  # a metric first seen live

    def test_a_restarted_generator_is_read_again(self):
        self.write(self.row(1), self.row(2), self.row(3))
        ds = build_dataset(self.folder)
        self.write(self.row(1, 5.0))  # same metadata, shorter file: rewritten
        self.assertSameData(refresh(ds), build_dataset(self.folder))
        self.write(self.row(1), self.row(2), self.row(3), self.row(4), seed=2)  # new metadata.json
        ds = refresh(ds)
        self.assertEqual(ds.metadata["seed"], 2)
        self.assertSameData(ds, build_dataset(self.folder))

    def test_a_dataset_not_read_from_files_is_left_alone(self):
        self.write(self.row(1))
        ds = replace(build_dataset(self.folder), source=None)
        self.assertIs(refresh(ds), ds)


class StoryDataTests(unittest.TestCase):
    """Every graphic and scenario on generated data: the eve of the story day up to its 20:00."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls._tmp.name)
        start = at(STORY - timedelta(days=1), "00:00")
        ticks = until(simulate(start, seed=42, story_days=[STORY]), at(STORY, "20:01"))
        write_dataset(ticks, cls.folder, metadata={"seed": 42, "start": start.isoformat(),
                                                   "story_day": STORY.isoformat()})
        cls.ds = build_dataset(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_dataset(self):
        ds = self.ds
        self.assertEqual(ds.last, at(STORY, "20:00"))
        self.assertEqual(ds.story_day, STORY)
        self.assertEqual(len(ds.streams), 14)
        self.assertEqual(len(ds.readings), 14 * 44 * 60 + 14)
        self.assertEqual(pickle.loads(pickle.dumps(ds)).last, ds.last)  # st.cache_data pickles it

    def test_latest_values_and_badges_at_the_slides_now(self):
        frame = latest(self.ds)
        self.assertEqual(len(frame), 14)
        self.assertEqual(frame.iloc[0][["room", "metric"]].tolist(), ["office", "temperature"])
        row = frame.set_index(["room", "metric"])
        self.assertEqual(row.loc[("balcony", "pm25"), "label"], "Bad")
        self.assertEqual(row.loc[("balcony", "pm25"), "level"], ACT)
        self.assertEqual(row.loc[("balcony", "pressure"), "label"], "Falling quickly")
        self.assertLessEqual(row.loc[("balcony", "pressure"), "change_3h"], -3.0)
        self.assertEqual(row.loc[("bedroom", "humidity"), "label"], "Air too dry")
        self.assertEqual(row.loc[("office", "co2"), "level"], OK)
        self.assertEqual(row.loc[("balcony", "temperature"), "label"], "")

    def test_tiles_and_room_plan(self):
        tiles = live_tiles(self.ds)
        self.assertEqual(len(tiles), 14)
        balcony_temperature = next(t for t in tiles if (t.room, t.metric) == ("balcony", "temperature"))
        self.assertIsNone(balcony_temperature.status)
        self.assertEqual(balcony_temperature.level, OK)

        cards = room_plan(self.ds)
        self.assertEqual([c.room for c in cards], ["office", "bedroom", "kitchen", "balcony"])
        self.assertEqual([len(c.tiles) for c in cards], [3, 3, 4, 4])
        balcony, bedroom = cards[3], cards[1]
        self.assertTrue(balcony.outdoor)
        self.assertEqual(balcony.level, ACT)
        self.assertIn("humidity", [t.metric for t in bedroom.alerts])
        self.assertTrue(all(t.level != OK for c in cards for t in c.alerts))

    def test_timeline_downsamples_but_keeps_the_peak(self):
        tl = metric_timeline(self.ds, "balcony", "pm25", max_points=500)
        raw = self.ds.series("balcony", "pm25")
        self.assertLessEqual(len(tl.series), 500)
        self.assertIsNotNone(tl.resampled)
        self.assertEqual(tl.peak.value, raw.max())
        self.assertGreaterEqual(tl.peak.value, tl.series["value"].max())
        self.assertEqual(tl.now.time, at(STORY, "20:00"))
        self.assertEqual(list(tl.zones["label"]), [z.label for z in PM25_ZONES])
        self.assertTrue(all(math.isfinite(v) for v in tl.zones[["y0", "y1"]].to_numpy().ravel()))
        self.assertTrue((tl.zones["y0"] < tl.zones["y1"]).all())
        self.assertEqual(set(tl.events["kind"]) - {"smog", "front"}, set())

    def test_timeline_window_and_events(self):
        tl = metric_timeline(self.ds, "kitchen", "smoke", start=at(STORY, "18:00"), end=at(STORY, "19:00"))
        self.assertIsNone(tl.resampled)
        self.assertEqual(len(tl.series), 61)
        self.assertEqual(tl.series["time"].min(), at(STORY, "18:00"))
        self.assertIn("Hood on, window open", list(tl.events["label"]))
        self.assertTrue(tl.events["time"].between(at(STORY, "18:00"), at(STORY, "19:00")).all())
        self.assertEqual(set(tl.series["level"]), {OK, ATTENTION})
        with self.assertRaises(ValueError):
            metric_timeline(self.ds, "balcony", "co2")

    def test_room_timelines(self):
        timelines = room_timelines(self.ds, "kitchen", last=timedelta(hours=6))
        self.assertEqual([t.metric for t in timelines], ["temperature", "humidity", "co2", "smoke"])
        self.assertTrue(timelines[1].zones.empty)  # humidity: no fixed bands
        self.assertTrue(all(t.series["time"].min() >= at(STORY, "14:00") for t in timelines))
        with self.assertRaises(ValueError):
            room_timelines(self.ds, "garage")

    def test_vpd_chart(self):
        chart = vpd_chart(self.ds)
        now = chart.points[chart.points["moment"] == "now"].set_index("room")
        self.assertEqual(list(now.index), ["office", "bedroom", "kitchen"])  # indoor rooms only
        self.assertEqual(now.loc["bedroom", "zone"], "Too dry")
        self.assertEqual(chart.focus, "bedroom")
        self.assertEqual(set(chart.curves["label"]), {"0.9 kPa", "1.8 kPa"})
        self.assertTrue(chart.curves["humidity"].between(0, 100).all())
        widths = (chart.bands["y1"] - chart.bands["y0"]).groupby(chart.bands["temperature"]).sum()
        self.assertTrue(((widths - 100).abs() < 1e-9).all())  # the three bands cover 0-100 %

        boils = self.ds.events[self.ds.events["label"].str.contains("(boil)", regex=False)]
        boiling = chart.points[chart.points["moment"] == "boiling"]
        self.assertEqual(len(boiling), 0 if boils.empty else 1)
        if not boils.empty:
            self.assertGreaterEqual(boiling["time"].iloc[0], boils["time"].iloc[0])  # during some boiling

        noon = vpd_chart(self.ds, at=at(STORY, "12:00"), include_boiling=False)
        self.assertTrue((noon.points["time"] == at(STORY, "12:00")).all())

    def test_vpd_boiling_point_is_the_most_humid_boiling(self):
        eve = STORY - timedelta(days=1)
        boilings = [(at(eve, "03:00"), at(eve, "03:20")), (at(STORY, "18:20"), at(STORY, "18:35"))]
        fake = pd.DataFrame(
            [{"time": t, "room": "kitchen", "kind": kind, "label": label}
             for begin, end in boilings
             for t, kind, label in ((begin, "cooking_start", "Cooking starts (boil)"),
                                    (end, "cooking_end", "Cooking ends"))])
        events = pd.concat([self.ds.events, fake]).sort_values("time", kind="stable").reset_index(drop=True)
        ds = replace(self.ds, events=events)
        humidity = self.ds.series("kitchen", "humidity")
        during = [humidity.loc[begin:end + timedelta(minutes=10)] for begin, end in boilings]

        def boiling_point(**kwargs):
            points = vpd_chart(ds, **kwargs).points
            return points[points["moment"] == "boiling"].iloc[0]

        wettest = max(during, key=lambda s: s.max())
        row = boiling_point()
        self.assertEqual((row["time"], row["humidity"]), (wettest.idxmax(), wettest.max()))
        self.assertEqual(row["label"], "Kitchen, boiling")
        row = boiling_point(at=at(eve, "04:00"))  # only the boilings up to `at` count
        self.assertEqual((row["time"], row["humidity"]), (during[0].idxmax(), during[0].max()))

    def test_story_scenarios_match_the_slides(self):
        scenarios = {s.key: s for s in story_scenarios(self.ds)}
        self.assertEqual(list(scenarios), ["smog", "smoke", "bedroom_co2", "office_co2"])

        smog = scenarios["smog"]
        self.assertEqual((smog.headline.zone, smog.badge_level), ("Bad", ACT))
        self.assertEqual(smog.headline_caption, "NOW, 20:00")
        self.assertIn("climbed since", smog.shows)

        smoke = scenarios["smoke"]
        self.assertTrue(6.5 <= smoke.headline.value < 8.0, smoke.headline)
        self.assertTrue(at(STORY, "18:32") <= smoke.headline.time <= at(STORY, "18:36"))
        self.assertTrue(smoke.badge.endswith("% of the alarm level"))
        self.assertIn("minutes after frying began", smoke.shows)
        self.assertEqual(smoke.thresholds, ((8.0, "Alarm level 8.0"),))
        self.assertEqual(list(smoke.events["label"]), ["Frying starts", "Hood on, window open"])

        bedroom = scenarios["bedroom_co2"]
        self.assertGreater(bedroom.headline.value, 2000)
        self.assertEqual(bedroom.badge, "Unacceptable")
        self.assertIn(f"under 1{NNBSP}000", bedroom.shows)

        office = scenarios["office_co2"]
        self.assertTrue(1300 <= office.headline.value <= 1600, office.headline)
        self.assertEqual((office.headline_caption, office.badge), ("AT NOON", "Ventilate"))
        self.assertIn("10 minutes of fresh air", office.shows)

        self.assertTrue(all(s.kicker.startswith(f"SCENARIO {s.number} · ") for s in scenarios.values()))

    def test_scenarios_need_the_story_day_and_their_window(self):
        self.assertEqual(story_scenarios(replace(self.ds, metadata={**self.ds.metadata, "story_day": None})), [])
        afternoon = pipe(self.ds, window(start=at(STORY, "12:00")))  # no night, no office morning
        self.assertEqual([s.key for s in story_scenarios(afternoon)], ["smog", "smoke"])


if __name__ == "__main__":
    unittest.main()
