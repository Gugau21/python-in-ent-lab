# Data contract: what the readers hand to `viz/`

The readers in `reader/` turn the generator's files into a list of dictionaries,
one per reading. Every file format gives the same records in the same order, so
the code after the readers never needs to know which file was read.

```python
from reader import read_readings, read_events_csv, read_metadata_json

records = read_readings("generated/readings_wide.csv")  # or readings.csv, readings.jsonl
events = read_events_csv("generated/events.csv")
metadata = read_metadata_json("generated/metadata.json")
```

## One reading

```python
{
    "time": "2026-12-20T18:34:00+01:00",
    "room": "kitchen",
    "sensor_id": "station-kitchen",
    "metric": "smoke",
    "value": 7.12,
    "unit": "%obs/m",
}
```

| Field | Rule |
|---|---|
| `time` | ISO 8601 text with a timezone, in one spelling (`2026-12-20T18:34:00+01:00`). The offset is kept as written: the generator writes the flat's local time, so 18:34 on the slides is 18:34 here. Compare times as datetimes, not as text. |
| `room` | Non-empty text: `office`, `bedroom`, `kitchen`, `balcony`. |
| `sensor_id` | Non-empty text, e.g. `station-kitchen`. |
| `metric` | One of the six below. |
| `value` | A finite `float`. A numeric string from a file is converted; a boolean, `nan` or `inf` is rejected. |
| `unit` | Must be the metric's unit below. Another unit is rejected, never converted. |

| `metric` | `unit` |
|---|---|
| `temperature` | `C` |
| `humidity` | `%` |
| `co2` | `ppm` |
| `smoke` | `%obs/m` |
| `pressure` | `hPa` |
| `pm25` | `ug/m3` |

A series is identified by **(room, sensor_id, metric)**. Rows of different
series are interleaved (all 14 sensors for one minute, then the next minute), so
group before you plot.

## One event

`read_events_csv` returns `{"time", "room", "kind", "label"}` dictionaries from
`events.csv`, e.g. `{"time": "2026-12-20T18:36:00+01:00", "room": "kitchen",
"kind": "hood_on", "label": "Hood on"}`. `time` follows the rule above; `room`
and `kind` are non-empty text; `label` is text. The kinds are listed in
[DATA_GENERATOR.md](DATA_GENERATOR.md#events).

## The readers

| File | Reader | Notes |
|---|---|---|
| `readings.csv` | `read_long_csv` | 40 MB a month, about 2.5 s |
| `readings_wide.csv` | `read_wide_csv` | needs `metadata.json` next to it (or pass `metadata=`) to know each column's room, sensor and unit; about 1.6 s a month |
| `readings.jsonl` | `read_json_lines` | only written with `generate.py --jsonl` |
| any of the three | `read_readings` | picks the reader from the extension and the CSV header |
| `events.csv` | `read_events_csv` | |
| `metadata.json` | `read_metadata_json` | the JSON as a dict: seed, start, end, story day, rooms, metrics, streams |

Each `read_*` for readings has a lazy twin, `iter_long_csv`, `iter_wide_csv`,
`iter_json_lines` and `iter_readings`, that yields one record at a time instead of
building a list of ~600,000 dictionaries.

The readers use only the standard library. They do not import pandas,
Streamlit or anything from `viz/`.

## What the readers do not do

They do not sort, remove duplicates, drop outliers, calibrate or fill gaps.
Records come out in file order. Those decisions belong to `viz/`, where they
stay visible.

## Bad data

`parse_record` (and `parse_event`) check each row. The first row that breaks a
rule stops the reader with `reader.BadDataError`, whose message names the file,
the line and the problem:

```
generated/readings.csv, line 3: value 'high' is not a number
```

A reader never returns the good rows before a bad one, and never replaces a bad
value with zero. Extra columns or JSON fields are ignored.

One exception: a last line without a line break is left out without an error.
In live mode (`generate.py --live`) the generator appends to the files every
minute, and a reader can catch it halfway through a line. The next read picks
that line up complete.
