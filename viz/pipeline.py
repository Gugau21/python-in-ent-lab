"""The data pipeline: from the generator's folder to a cleaned Dataset.

Every step is a small function that takes the output of the step before, so the
steps compose like the generator's stream helpers (generator/stream.py):

    ds = pipe("generated", load, to_frames, clean)               # = build_dataset("generated")
    day = pipe(ds, window(last=timedelta(days=1)))               # keep the last 24 hours
    tiles = pipe("generated", load, to_frames, clean, live_tiles)  # shapers are stages too

    load        folder   -> RawData   the readers' records, events and metadata (reader/)
    to_frames   RawData  -> Dataset   records -> pandas, times in the flat's local time
    clean       Dataset  -> Dataset   sort by time, drop duplicate readings
    window(...) Dataset  -> Dataset   keep one stretch of time (a stage factory)

The readers check every row and keep file order; sorting and removing
duplicates happen here, where they stay visible (docs/DATA_CONTRACT.md).
"""
import functools
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import cached_property
from pathlib import Path

import pandas as pd

from reader import (
    EVENT_COLUMNS, READING_COLUMNS, UNIT_OF_METRIC, read_events_csv, read_metadata_json, read_readings,
    read_wide_csv,
)

#: Readings files `load` looks for, fastest to read first.
READINGS_FILES: tuple[str, ...] = ("readings_wide.csv", "readings.csv", "readings.jsonl")

TimeLike = datetime | date | pd.Timestamp | str


def pipe(value, *stages: Callable):
    """Pass `value` through `stages` from left to right: pipe(x, f, g) == g(f(x))."""
    return functools.reduce(lambda acc, stage: stage(acc), stages, value)


@dataclass(frozen=True, eq=False)
class RawData:
    """What the readers returned, untouched."""
    records: list[dict]
    events: list[dict]
    metadata: dict


@dataclass(frozen=True, eq=False)
class Dataset:
    """Readings and events as DataFrames, plus metadata.json.

    readings: time (tz-aware, the flat's local offset), room, sensor_id, metric, value, unit
    events:   time, room, kind, label
    """
    readings: pd.DataFrame
    events: pd.DataFrame
    metadata: dict
    tz: tzinfo

    # ---- what the data covers -------------------------------------------------
    @property
    def first(self) -> pd.Timestamp | None:
        return None if self.readings.empty else self.readings["time"].iloc[0]

    @property
    def last(self) -> pd.Timestamp | None:
        """Time of the newest reading: the "now" of the graphics."""
        return None if self.readings.empty else self.readings["time"].iloc[-1]

    @property
    def story_day(self) -> date | None:
        """The day that replays the presentation's scenarios (metadata.json), if any."""
        day = self.metadata.get("story_day")
        return date.fromisoformat(day) if day else None

    @cached_property
    def streams(self) -> list[tuple[str, str]]:
        """The (room, metric) streams in metadata.json order, or in order of appearance."""
        listed = self.metadata.get("streams")
        if listed:
            return [(s["room"], s["metric"]) for s in listed]
        pairs = self.readings[["room", "metric"]].drop_duplicates()
        return list(pairs.itertuples(index=False, name=None))

    # ---- labels from metadata.json --------------------------------------------
    def room(self, key: str) -> dict:
        """metadata.json's entry for a room: label, purpose, outdoor, metrics, sensor_id."""
        info = self.metadata.get("rooms", {}).get(key, {})
        return {"key": key, "label": key.title(), "purpose": "", "outdoor": False,
                "metrics": [m for r, m in self.streams if r == key], **info}

    def metric(self, key: str) -> dict:
        """metadata.json's entry for a metric: label, unit, display_unit."""
        info = self.metadata.get("metrics", {}).get(key, {})
        unit = UNIT_OF_METRIC.get(key, "")
        return {"key": key, "label": key, "unit": unit, "display_unit": unit, **info}

    # ---- series ---------------------------------------------------------------
    @cached_property
    def _series(self) -> dict[tuple[str, str], pd.Series]:
        groups = self.readings.groupby(["room", "metric"], observed=True, sort=False)
        return {
            (str(room), str(metric)): pd.Series(group["value"].to_numpy(), index=pd.DatetimeIndex(group["time"]),
                                                name=f"{room}_{metric}")
            for (room, metric), group in groups
        }

    def series(self, room: str, metric: str) -> pd.Series:
        """One stream's values indexed by time (sorted after `clean`); empty if there are none."""
        found = self._series.get((room, metric))
        if found is None:
            return pd.Series([], index=pd.DatetimeIndex([], tz=self.tz), dtype="float64", name=f"{room}_{metric}")
        return found

    def time(self, value: TimeLike) -> pd.Timestamp:
        """`value` as a Timestamp in the flat's timezone; a naive time is taken as local time."""
        moment = pd.Timestamp(value)
        return moment.tz_localize(self.tz) if moment.tzinfo is None else moment.tz_convert(self.tz)


# ---- the stages -----------------------------------------------------------------

def load(folder: str | Path) -> RawData:
    """Read a generator folder with the readers: readings, events.csv and metadata.json.

    Takes the first readings file found in READINGS_FILES. A missing events.csv
    gives no events; bad rows raise reader.BadDataError, as in the readers.
    """
    folder = Path(folder)
    path = next((folder / name for name in READINGS_FILES if (folder / name).exists()), None)
    if path is None:
        raise FileNotFoundError(f"{folder}: no {', '.join(READINGS_FILES)}; run `uv run generate.py` first")
    metadata = read_metadata_json(folder / "metadata.json")
    if path.name == "readings_wide.csv":
        records = read_wide_csv(path, metadata)  # pass metadata: read it once, not twice
    else:
        records = read_readings(path)
    events_path = folder / "events.csv"
    events = read_events_csv(events_path) if events_path.exists() else []
    return RawData(records, events, metadata)


def to_frames(raw: RawData) -> Dataset:
    """Turn the records into DataFrames.

    Times become tz-aware Timestamps in the flat's offset (the one the files are
    written in), so 18:34 in the file is 18:34 here. Text columns become
    categories: a month is ~600,000 rows but only 14 streams.
    """
    tz = _flat_timezone(raw)
    readings = pd.DataFrame.from_records(raw.records, columns=list(READING_COLUMNS))
    readings["time"] = _to_times(readings["time"], tz)
    readings["value"] = readings["value"].astype("float64")
    for column in ("room", "sensor_id", "metric", "unit"):
        readings[column] = readings[column].astype("category")
    events = pd.DataFrame.from_records(raw.events, columns=list(EVENT_COLUMNS))
    events["time"] = _to_times(events["time"], tz)
    return Dataset(readings, events, raw.metadata, tz)


def clean(ds: Dataset) -> Dataset:
    """Sort by time (stable, so the stream order within a minute stays) and drop duplicate
    readings of one stream at one time, keeping the last one written."""
    readings = (ds.readings.sort_values("time", kind="stable")
                .drop_duplicates(["time", "room", "metric"], keep="last")
                .reset_index(drop=True))
    events = ds.events.sort_values("time", kind="stable").drop_duplicates().reset_index(drop=True)
    return replace(ds, readings=readings, events=events)


def window(start: TimeLike | None = None, end: TimeLike | None = None, *,
           last: timedelta | None = None) -> Callable[[Dataset], Dataset]:
    """A stage that keeps readings and events with start <= time <= end.

    `end` defaults to the newest reading; `last` sets start to end - last.
    Naive times and dates are taken in the flat's local time.

        pipe(ds, window(last=timedelta(hours=24)))
        pipe(ds, window("2026-12-20T18:00", "2026-12-20T19:00"))
    """
    def stage(ds: Dataset) -> Dataset:
        high = ds.time(end) if end is not None else ds.last
        if start is not None:
            low = ds.time(start)
        elif last is not None and high is not None:
            low = high - last
        else:
            low = None
        return replace(ds, readings=_between(ds.readings, low, high), events=_between(ds.events, low, high))
    return stage


def build_dataset(folder: str | Path) -> Dataset:
    """The whole pipeline up to a clean Dataset: pipe(folder, load, to_frames, clean)."""
    return pipe(folder, load, to_frames, clean)


# ---- helpers --------------------------------------------------------------------

def _flat_timezone(raw: RawData) -> tzinfo:
    """The offset the files are written in: the first reading's, else metadata's start, else UTC."""
    for text in ([raw.records[0]["time"]] if raw.records else []) + [raw.metadata.get("start")]:
        if text:
            return datetime.fromisoformat(text).tzinfo or timezone.utc
    return timezone.utc


def _to_times(texts: pd.Series, tz: tzinfo) -> pd.Series:
    """ISO 8601 texts -> tz-aware Timestamps in `tz`. Parses each distinct time once
    (a minute repeats 14 times in the long format)."""
    codes, uniques = pd.factorize(texts)
    times = pd.to_datetime(pd.Index(uniques, dtype="object"), format="ISO8601", utc=True).tz_convert(tz)
    return pd.Series(times[codes], index=texts.index, name=texts.name)


def _between(frame: pd.DataFrame, low: pd.Timestamp | None, high: pd.Timestamp | None) -> pd.DataFrame:
    keep = pd.Series(True, index=frame.index)
    if low is not None:
        keep &= frame["time"] >= low
    if high is not None:
        keep &= frame["time"] <= high
    return frame[keep].reset_index(drop=True)
