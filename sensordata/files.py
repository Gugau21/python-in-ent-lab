"""Write a stream of ticks to files the dashboard can read.

One folder (default ``generated/``) holds:

    readings.csv        long format, one reading per row (DATA_CONTRACT.md)
    readings_wide.csv   one row per minute, one column per stream: easiest for charts
    events.csv          labelled moments: "Window opened", "Food burning!", ...
    latest.json         the newest value of every stream, with its status word
    metadata.json       how the data was made, plus rooms, units and zones
    readings.jsonl      (optional) the long format as JSON Lines

The writer consumes the stream one tick at a time, so it works the same for a
finite month of history and for an endless live run.
"""
import csv
import json
import os
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import asdict
from math import inf
from pathlib import Path

from .catalog import (
    COLUMNS,
    INDOOR_ROOMS,
    METRICS,
    ROOMS,
    STREAMS,
    ZONES,
    pressure_tendency,
    zone_for,
)
from .physics import vpd_kpa
from .stream import Tick, records

LONG_FIELDS = ("time", "room", "sensor_id", "metric", "value", "unit")
EVENT_FIELDS = ("time", "room", "kind", "label")


def write_json_atomic(path: Path, payload: dict) -> None:
    """Replace a JSON file in one step, so a reader never sees half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for _ in range(50):  # Windows refuses while a reader has the file open: retry
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.02)


def _number(value: float) -> str:
    return repr(value) if isinstance(value, float) else str(value)


def catalog_as_dict() -> dict:
    def zones(items):
        return [
            {**asdict(z), "low": None if z.low == -inf else z.low, "high": None if z.high == inf else z.high}
            for z in items
        ]

    return {
        "rooms": {k: {**asdict(r), "metrics": list(r.metrics)} for k, r in ROOMS.items()},
        "metrics": {k: asdict(m) for k, m in METRICS.items()},
        "streams": [{"room": r, "metric": m, "column": f"{r}_{m}"} for r, m in STREAMS],
        "zones": {k: zones(v) for k, v in ZONES.items()},
    }


class DatasetWriter:
    """Appends ticks to the dataset files. Use it as a context manager."""

    def __init__(self, folder: Path, every: int = 1, jsonl: bool = False):
        self.folder = Path(folder)
        self.every = every
        self.jsonl = jsonl
        self.count = 0  # ticks written as readings
        self.recent = {c: deque(maxlen=24 * 60 // every + 1) for c in COLUMNS}  # last 24 h
        self.last_tick: Tick | None = None

    def __enter__(self):
        self.folder.mkdir(parents=True, exist_ok=True)

        def open_csv(name, header):
            stream = (self.folder / name).open("w", encoding="utf-8", newline="")
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(header)
            return stream, writer

        self._long_file, self._long = open_csv("readings.csv", LONG_FIELDS)
        self._wide_file, self._wide = open_csv("readings_wide.csv", ("time", *COLUMNS))
        self._events_file, self._events = open_csv("events.csv", EVENT_FIELDS)
        self._jsonl_file = (self.folder / "readings.jsonl").open("w", encoding="utf-8", newline="\n") if self.jsonl else None
        return self

    def __exit__(self, *exc):
        for stream in (self._long_file, self._wide_file, self._events_file, self._jsonl_file):
            if stream is not None:
                stream.close()
        if self.last_tick is not None:
            self.write_latest()
        return False

    def write(self, tick: Tick) -> None:
        for event in tick.events:
            self._events.writerow((event.time.isoformat(), event.room, event.kind, event.label))
        minute = tick.time.hour * 60 + tick.time.minute
        if minute % self.every:
            return
        stamp = tick.time.isoformat()
        rows = list(records([tick]))
        self._long.writerows([[r[f] if f != "value" else _number(r[f]) for f in LONG_FIELDS] for r in rows])
        self._wide.writerow([stamp, *(_number(tick.values[c]) for c in COLUMNS)])
        if self._jsonl_file is not None:
            self._jsonl_file.write("".join(json.dumps(r) + "\n" for r in rows))
        for column in COLUMNS:
            self.recent[column].append(tick.values[column])
        self.count += 1
        self.last_tick = tick

    def flush(self) -> None:
        for stream in (self._long_file, self._wide_file, self._events_file, self._jsonl_file):
            if stream is not None:
                stream.flush()

    def write_latest(self) -> None:
        """latest.json: one entry per stream, ready for a "live value" tile."""
        tick = self.last_tick
        streams = []
        for room, metric in STREAMS:
            column = f"{room}_{metric}"
            value = tick.values[column]
            history = self.recent[column]
            zone = zone_for(metric, value, room)
            entry = {
                "room": room,
                "metric": metric,
                "column": column,
                "value": value,
                "unit": METRICS[metric].unit,
                "display_unit": METRICS[metric].display_unit,
                "min_24h": min(history),
                "max_24h": max(history),
                "status": zone.label if zone else None,
                "level": zone.level if zone else "info",
                "advice": zone.advice if zone else "",
            }
            if metric == "pressure":
                steps = 3 * 60 // self.every
                if len(history) > steps:
                    change = round(value - history[-1 - steps], 1)
                    tendency = pressure_tendency(change)
                    entry |= {"change_3h": change, "status": tendency.label,
                              "level": tendency.level, "advice": tendency.advice}
            streams.append(entry)
        vpd = {}
        for room in INDOOR_ROOMS:
            kpa = round(vpd_kpa(tick.values[f"{room}_temperature"], tick.values[f"{room}_humidity"]), 2)
            zone = zone_for("vpd", kpa)
            vpd[room] = {"value": kpa, "unit": "kPa", "status": zone.label, "level": zone.level,
                         "advice": zone.advice}
        write_json_atomic(self.folder / "latest.json", {
            "time": tick.time.isoformat(),
            "streams": streams,
            "vpd": vpd,
        })


def write_dataset(ticks: Iterable[Tick], folder: Path, *, every: int = 1, jsonl: bool = False,
                  metadata: dict | None = None,
                  on_tick: Callable[[DatasetWriter, Tick], None] | None = None) -> int:
    """Consume `ticks` (finite or not) into `folder`; return the number of readings rows per stream."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    write_json_atomic(folder / "metadata.json", {**(metadata or {}), **catalog_as_dict()})
    with DatasetWriter(folder, every=every, jsonl=jsonl) as writer:
        for tick in ticks:
            writer.write(tick)
            if on_tick is not None:
                on_tick(writer, tick)
    return writer.count
