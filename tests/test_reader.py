"""Checks for the readers (reader/): the record contract and every file format.

Run with the other checks:  uv run python -m unittest discover -s tests -p "*.py" -v
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from generator import METRICS, simulate, until
from generator.files import write_dataset
from reader import (
    UNIT_OF_METRIC, BadDataError, ReadPosition, iter_readings, parse_event, parse_record,
    read_events_csv, read_json_lines, read_long_csv, read_metadata_json, read_new_events_csv, read_new_readings,
    read_readings, read_wide_csv,
)

CET = timezone(timedelta(hours=1))
GOOD = {
    "time": "2026-12-20T18:34:00+01:00",
    "room": "kitchen",
    "sensor_id": "station-kitchen",
    "metric": "smoke",
    "value": "7.12",
    "unit": "%obs/m",
}
HEADER = "time,room,sensor_id,metric,value,unit\n"
ROW = "2026-12-20T18:34:00+01:00,kitchen,station-kitchen,smoke,7.12,%obs/m\n"


class ParseRecordTests(unittest.TestCase):
    def test_a_good_row_becomes_a_new_record_with_a_float(self):
        raw = {**GOOD, "extra": "ignored"}
        record = parse_record(raw)
        self.assertEqual(record, {**GOOD, "value": 7.12})
        self.assertIsNot(record, raw)
        self.assertEqual(raw["value"], "7.12")  # the input is not changed

    def test_units_match_the_generator_catalog(self):
        self.assertEqual(UNIT_OF_METRIC, {key: metric.unit for key, metric in METRICS.items()})

    def test_every_metric_with_its_unit_is_accepted(self):
        for metric, unit in UNIT_OF_METRIC.items():
            with self.subTest(metric=metric):
                self.assertEqual(parse_record({**GOOD, "metric": metric, "unit": unit})["metric"], metric)

    def test_time_keeps_its_offset_in_one_spelling(self):
        self.assertEqual(parse_record({**GOOD, "time": "2026-12-20 18:34+01:00"})["time"],
                         "2026-12-20T18:34:00+01:00")
        self.assertEqual(parse_record({**GOOD, "time": "2026-12-20T17:34:00Z"})["time"],
                         "2026-12-20T17:34:00+00:00")

    def test_broken_rows_are_rejected(self):
        cases = {
            "missing field": {k: v for k, v in GOOD.items() if k != "unit"},
            "empty room": {**GOOD, "room": "  "},
            "unknown metric": {**GOOD, "metric": "noise"},
            "wrong unit": {**GOOD, "metric": "temperature", "unit": "F"},
            "text value": {**GOOD, "value": "high"},
            "empty value": {**GOOD, "value": ""},
            "boolean value": {**GOOD, "value": True},
            "not finite": {**GOOD, "value": "nan"},
            "infinite": {**GOOD, "value": float("inf")},
            "no timezone": {**GOOD, "time": "2026-12-20T18:34:00"},
            "not a time": {**GOOD, "time": "yesterday"},
            "not an object": ["time", "room"],
        }
        for name, raw in cases.items():
            with self.subTest(name), self.assertRaises(BadDataError):
                parse_record(raw)

    def test_numbers_from_json_are_accepted(self):
        self.assertEqual(parse_record({**GOOD, "value": 7})["value"], 7.0)

    def test_events(self):
        raw = {"time": "2026-12-20T18:36:00+01:00", "room": "kitchen", "kind": "hood_on", "label": "Hood on"}
        self.assertEqual(parse_event(raw), raw)
        with self.assertRaises(BadDataError):
            parse_event({**raw, "kind": ""})


class GeneratedFileTests(unittest.TestCase):
    """Read real generator output: two hours ending at the slides' 'now'."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls._tmp.name)
        end = datetime(2026, 12, 20, 20, 0, tzinfo=CET)
        ticks = until(simulate(end - timedelta(hours=2), seed=42, story_days=[end.date()]), end)
        write_dataset(ticks, cls.folder, jsonl=True, metadata={"seed": 42})

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_three_formats_give_the_same_records(self):
        long = read_long_csv(self.folder / "readings.csv")
        self.assertEqual(len(long), 120 * 14)
        self.assertEqual(read_wide_csv(self.folder / "readings_wide.csv"), long)
        self.assertEqual(read_json_lines(self.folder / "readings.jsonl"), long)

    def test_read_readings_picks_the_reader(self):
        long = read_long_csv(self.folder / "readings.csv")
        for name in ("readings.csv", "readings_wide.csv", "readings.jsonl"):
            with self.subTest(name):
                self.assertEqual(read_readings(self.folder / name), long)
        with self.assertRaises(BadDataError):
            read_readings(self.folder / "metadata.json")

    def test_readers_are_lazy(self):
        first = next(iter_readings(self.folder / "readings_wide.csv"))
        self.assertEqual((first["room"], first["metric"]), ("office", "temperature"))

    def test_story_values_survive_reading(self):
        last = {(r["room"], r["metric"]): r["value"] for r in read_long_csv(self.folder / "readings.csv")}
        self.assertAlmostEqual(last["balcony", "pm25"], 92, delta=5)
        self.assertAlmostEqual(last["balcony", "pressure"], 1003, delta=1.5)

    def test_events_and_metadata(self):
        kinds = {e["kind"] for e in read_events_csv(self.folder / "events.csv")}
        self.assertIn("burning", kinds)
        metadata = read_metadata_json(self.folder / "metadata.json")
        self.assertEqual(metadata["seed"], 42)
        self.assertEqual(len(metadata["streams"]), 14)

    def grow(self, name, read_new, read_all):
        """Let a copy of `name` grow in pieces, cut anywhere (also mid-line), as in live mode.

        Reading the new rows after each piece must add up to reading the whole file once.
        """
        content = (self.folder / name).read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / name
            (Path(tmp) / "metadata.json").write_bytes((self.folder / "metadata.json").read_bytes())
            for cuts in ([], [5], [len(content) // 3, len(content) // 3 + 1, 2 * len(content) // 3]):
                with self.subTest(name=name, cuts=cuts):
                    records, position = [], None
                    for cut in [*cuts, len(content)]:
                        copy.write_bytes(content[:cut])
                        new, position = read_new(copy, position)
                        records += new
                    self.assertEqual(records, read_all(copy))
                    self.assertEqual(read_new(copy, position), ([], position))
            self.assertEqual(position, ReadPosition(len(content), content.count(b"\n") + 1))

    def test_live_readings_add_up_to_the_whole_file(self):
        for name in ("readings.csv", "readings_wide.csv", "readings.jsonl"):
            self.grow(name, read_new_readings, read_readings)

    def test_live_events_add_up_to_the_whole_file(self):
        self.grow("events.csv", read_new_events_csv, read_events_csv)


class BrokenFileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding="utf-8", newline="")
        return path

    def test_error_names_file_and_line_of_the_first_bad_row(self):
        path = self.write("readings.csv", HEADER + ROW + ROW.replace("7.12", "high") + ROW.replace("C", "F"))
        with self.assertRaisesRegex(BadDataError, r"readings\.csv, line 3: value 'high'"):
            read_long_csv(path)

    def test_missing_column(self):
        path = self.write("readings.csv", "time,room,metric,value,unit\n")
        with self.assertRaisesRegex(BadDataError, "sensor_id"):
            read_long_csv(path)

    def test_short_row(self):
        path = self.write("readings.csv", HEADER + "2026-12-20T18:34:00+01:00,kitchen\n")
        with self.assertRaisesRegex(BadDataError, "line 2: missing sensor_id, metric, value, unit"):
            read_long_csv(path)

    def test_half_written_last_line_is_left_out(self):
        """Live mode: the generator may be halfway through a line."""
        path = self.write("readings.csv", HEADER + ROW + ROW[:30])
        self.assertEqual(len(read_long_csv(path)), 1)
        path = self.write("readings.jsonl", json.dumps(GOOD) + "\n" + json.dumps(GOOD)[:20])
        self.assertEqual(len(read_json_lines(path)), 1)

    def test_live_read_before_the_header_is_written(self):
        path = self.write("readings.csv", HEADER[:10])
        self.assertEqual(read_new_readings(path), ([], None))
        path = self.write("readings.csv", HEADER)
        self.assertEqual(read_new_readings(path), ([], ReadPosition(len(HEADER), 2)))

    def test_live_error_names_the_line_and_keeps_the_position(self):
        path = self.write("readings.csv", HEADER + ROW)
        records, position = read_new_readings(path)
        self.assertEqual(len(records), 1)
        self.write("readings.csv", HEADER + ROW + ROW + ROW.replace("7.12", "high"))
        with self.assertRaisesRegex(BadDataError, r"readings\.csv, line 4: value 'high'"):
            read_new_readings(path, position)
        self.write("readings.csv", HEADER + ROW + ROW + ROW)  # a retry from the same position works
        self.assertEqual(len(read_new_readings(path, position)[0]), 2)

    def test_live_read_of_a_rewritten_file(self):
        path = self.write("readings.csv", HEADER + ROW + ROW)
        _, position = read_new_readings(path)
        for text in (HEADER, HEADER + ROW[:40] + ROW + ROW):  # shorter, or no line starts at the position
            self.write("readings.csv", text)
            with self.assertRaisesRegex(BadDataError, "rewritten"):
                read_new_readings(path, position)

    def test_windows_line_endings(self):
        path = self.write("readings.csv", (HEADER + ROW).replace("\n", "\r\n"))
        self.assertEqual(read_long_csv(path)[0]["unit"], "%obs/m")
        self.assertEqual(read_new_readings(path)[0], read_long_csv(path))

    def test_jsonl_errors(self):
        path = self.write("readings.jsonl", json.dumps(GOOD) + "\n\n{not json}\n")
        with self.assertRaisesRegex(BadDataError, "line 3: not JSON"):
            read_json_lines(path)
        path = self.write("readings.jsonl", json.dumps({**GOOD, "unit": "C"}) + "\n")
        with self.assertRaisesRegex(BadDataError, "line 1: unit 'C' is wrong for smoke"):
            read_json_lines(path)

    def test_wide_csv_needs_metadata_that_knows_every_column(self):
        path = self.write("readings_wide.csv", "time,kitchen_smoke\n2026-12-20T18:34:00+01:00,7.12\n")
        with self.assertRaises(FileNotFoundError):
            read_wide_csv(path)
        metadata = {
            "rooms": {"kitchen": {"sensor_id": "station-kitchen"}},
            "metrics": {"smoke": {"unit": "%obs/m"}},
            "streams": [{"room": "kitchen", "metric": "smoke", "column": "kitchen_smoke"}],
        }
        self.assertEqual(read_wide_csv(path, metadata), [{**GOOD, "value": 7.12}])
        path = self.write("readings_wide.csv", "time,kitchen_noise\n")
        with self.assertRaisesRegex(BadDataError, "kitchen_noise"):
            read_wide_csv(path, metadata)

    def test_wide_csv_empty_cell(self):
        metadata = {
            "rooms": {"kitchen": {"sensor_id": "station-kitchen"}},
            "metrics": {"smoke": {"unit": "%obs/m"}, "co2": {"unit": "ppm"}},
            "streams": [{"room": "kitchen", "metric": "smoke", "column": "kitchen_smoke"},
                        {"room": "kitchen", "metric": "co2", "column": "kitchen_co2"}],
        }
        path = self.write("readings_wide.csv", "time,kitchen_smoke,kitchen_co2\n2026-12-20T18:34:00+01:00,7.12,\n")
        with self.assertRaisesRegex(BadDataError, "line 2: value '' is not a number"):
            read_wide_csv(path, metadata)
        path = self.write("readings_wide.csv", "time,kitchen_smoke,kitchen_co2\n2026-12-20T18:34:00+01:00,7.12\n")
        with self.assertRaisesRegex(BadDataError, "line 2: 2 cells, expected 3"):
            read_wide_csv(path, metadata)


if __name__ == "__main__":
    unittest.main()
