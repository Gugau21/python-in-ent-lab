"""Reading files for the dashboard pages, with no Streamlit dependency.

Files may be growing while we read them, so a failed read returns the last good
records together with the error instead of nothing.
"""
from collections.abc import MutableMapping
from datetime import tzinfo
from pathlib import Path

import pandas as pd

from readers import read_data

ROOT = Path(__file__).resolve().parents[1]
SUFFIX_FORMAT = {".csv": "csv", ".json": "json", ".jsonl": "jsonl"}
COLUMNS = ["time", "room", "sensor_id", "metric", "value", "unit"]

# How each metric is named and written on screen (the files use ASCII "C").
DISPLAY_UNITS = {"temperature": "°C", "humidity": "%", "pressure": "hPa", "co2": "ppm",
                 "smoke": "% obs/m", "pm25": "µg/m³", "vpd": "kPa"}
METRIC_NAMES = {"temperature": "Temperature", "humidity": "Humidity", "pressure": "Pressure",
                "co2": "CO₂", "smoke": "Smoke density", "pm25": "PM2.5",
                "vpd": "Vapour-pressure deficit"}
# Most telling first: air quality, then comfort, then weather.
METRIC_ORDER = ["co2", "smoke", "temperature", "humidity", "pressure", "pm25"]


def relative(path: Path) -> str:
    """A project-relative label, so pages never show this computer's full paths."""
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(path).name


# One parsed copy per file: a growing live file replaces its entry instead of
# piling up a stale copy on every refresh.
_PARSED: dict[str, tuple[int, int, tuple[dict, ...]]] = {}


def _load(path: str, file_format: str, mtime_ns: int, size: int) -> tuple[dict, ...]:
    """Parse a file unless this version (same mtime and size) is already cached."""
    cached = _PARSED.get(path)
    if cached and cached[:2] == (mtime_ns, size):
        return cached[2]
    records = tuple(read_data(Path(path), file_format))
    _PARSED[path] = (mtime_ns, size, records)
    return records


def read_latest(path: Path, memory: MutableMapping) -> tuple[list[dict], str | None]:
    """Return (records, error). On failure, the last good records from `memory`."""
    path = Path(path)
    key = f"good:{path}"
    try:
        stat = path.stat()
        records = list(_load(str(path), SUFFIX_FORMAT[path.suffix], stat.st_mtime_ns,
                             stat.st_size))
    except (OSError, ValueError, KeyError) as error:
        message = str(error).replace(str(path), relative(path))
        return list(memory.get(key, [])), message
    memory[key] = records
    return records, None


def to_frame(records: list[dict], zone: tzinfo | None = None) -> pd.DataFrame:
    """Records as a DataFrame; times converted to `zone` for display when given."""
    frame = pd.DataFrame(records, columns=COLUMNS)
    frame["time"] = pd.to_datetime(frame["time"], utc=True)
    if zone is not None:
        frame["time"] = frame["time"].dt.tz_convert(zone)
    return frame


def ordered_metrics(metrics: set[str]) -> list[str]:
    return [m for m in METRIC_ORDER if m in metrics] + sorted(metrics - set(METRIC_ORDER))
