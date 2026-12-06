"""Read the simulator's files incrementally.

The readings file only grows, so we remember how many bytes we have already
parsed and read just the new tail on each refresh. A new simulator run
(different run_id in status.json, or a shorter file) starts from scratch.
Only complete lines are consumed: a line the writer is still flushing waits
for the next refresh.
"""
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from home.catalog import METRICS, ROOMS


@dataclass
class LiveStore:
    folder: Path
    offset: int = 0
    run_id: str | None = None
    chunks: dict[str, list[pd.DataFrame]] = field(default_factory=dict)
    rooms: dict[str, pd.DataFrame] = field(default_factory=dict)
    version: int = 0  # bumps whenever `frame` changes
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def readings_path(self) -> Path:
        return self.folder / "readings.jsonl"

    def status(self) -> dict:
        try:
            return json.loads((self.folder / "status.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def events(self) -> pd.DataFrame:
        path = self.folder / "events.jsonl"
        try:
            rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        except (OSError, json.JSONDecodeError):
            rows = []
        frame = pd.DataFrame(rows, columns=["time", "room", "label"])
        frame["time"] = pd.to_datetime(frame["time"], utc=True)
        return frame

    def _reset(self, run_id: str | None) -> None:
        self.offset, self.run_id = 0, run_id
        self.chunks, self.rooms = {}, {}
        self.version += 1

    def refresh(self) -> dict[str, pd.DataFrame]:
        """Return room -> frame indexed by time, one column per metric."""
        with self.lock:
            run_id = self.status().get("run_id")
            try:
                size = self.readings_path.stat().st_size
            except OSError:
                self._reset(run_id)
                return dict(self.rooms)
            if run_id != self.run_id or size < self.offset:
                self._reset(run_id)
            if size == self.offset:
                return dict(self.rooms)

            with open(self.readings_path, "rb") as handle:
                handle.seek(self.offset)
                blob = handle.read(size - self.offset)
            end = blob.rfind(b"\n")
            if end < 0:
                return dict(self.rooms)
            self.offset += end + 1
            rows = [json.loads(line) for line in blob[: end + 1].splitlines() if line.strip()]
            if rows:
                chunk = pd.DataFrame(rows, columns=["time", "room", "metric", "value"])
                chunk["time"] = pd.to_datetime(chunk["time"], utc=True)
                for room, part in wide(chunk).items():
                    parts = self.chunks.setdefault(room, [])
                    parts.append(part)
                    if len(parts) > 50:  # keep concatenation cheap
                        self.chunks[room] = parts = [pd.concat(parts)]
                    self.rooms[room] = pd.concat(parts) if len(parts) > 1 else parts[0]
                self.version += 1
            return dict(self.rooms)


def wide(long: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """room -> frame indexed by time with one column per metric."""
    out = {}
    if long.empty:
        return out
    for room in ROOMS:
        part = long[long["room"] == room]
        if part.empty:
            continue
        table = part.pivot_table(index="time", columns="metric", values="value")
        table.columns = [str(c) for c in table.columns]
        table.columns.name = None
        out[room] = table.sort_index()
    return out


def window(frame: pd.DataFrame, hours: float | None) -> pd.DataFrame:
    if frame.empty or hours is None:
        return frame
    end = frame.index.max()
    return frame[frame.index > end - pd.Timedelta(hours=hours)]


def fmt(metric: str, value: float) -> str:
    m = METRICS[metric]
    return f"{value:,.{m.decimals}f}"
