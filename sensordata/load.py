"""Read the generated files into pandas. This is the part the dashboard needs.

    from sensordata import load

    wide = load.wide()               # DataFrame: index = time, one column per stream
    now = load.latest()              # DataFrame: one row per stream, value + status word
    events = load.events()           # DataFrame: labelled moments for chart annotations
    long = load.readings()           # DataFrame: DATA_CONTRACT.md format, one reading per row

Every function takes an optional folder (default ``generated/``). The files
are re-read on every call; in Streamlit wrap them in ``st.cache_data(ttl=...)``.
"""
import json
from pathlib import Path

import pandas as pd

from .catalog import COLUMNS, INDOOR_ROOMS, pressure_tendency, zone_for
from .cli import DEFAULT_FOLDER
from .physics import vpd_kpa


def _folder(folder) -> Path:
    path = Path(folder) if folder is not None else DEFAULT_FOLDER
    if not (path / "readings_wide.csv").exists():
        raise FileNotFoundError(f"No generated data in {path}. Run: uv run generate.py")
    return path


def _times(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, format="ISO8601")


def wide(folder=None) -> pd.DataFrame:
    """One row per timestamp, one float column per stream ("office_co2", ...), time as index.

    In live mode the generator may be half-way through writing the last line;
    an incomplete last row is dropped.
    """
    frame = pd.read_csv(_folder(folder) / "readings_wide.csv", on_bad_lines="skip")
    frame = frame.dropna(subset=list(COLUMNS))
    frame["time"] = _times(frame["time"])
    return frame.set_index("time")


def readings(folder=None) -> pd.DataFrame:
    """Long format: time, room, sensor_id, metric, value, unit. Bigger and slower than `wide`."""
    frame = pd.read_csv(_folder(folder) / "readings.csv", on_bad_lines="skip").dropna()
    frame["time"] = _times(frame["time"])
    return frame


def events(folder=None) -> pd.DataFrame:
    """time, room, kind, label: draw them as vertical lines with a caption."""
    frame = pd.read_csv(_folder(folder) / "events.csv", on_bad_lines="skip").dropna()
    frame["time"] = _times(frame["time"])
    return frame


def latest(folder=None) -> pd.DataFrame:
    """One row per stream: value, unit, 24 h min/max, status, level (ok/warn/act/info), advice."""
    payload = json.loads((_folder(folder) / "latest.json").read_text(encoding="utf-8"))
    frame = pd.DataFrame(payload["streams"])
    frame.insert(0, "time", pd.Timestamp(payload["time"]))
    return frame


def latest_vpd(folder=None) -> pd.DataFrame:
    """VPD (kPa) now in each indoor room, with its comfort status."""
    payload = json.loads((_folder(folder) / "latest.json").read_text(encoding="utf-8"))
    return pd.DataFrame.from_dict(payload["vpd"], orient="index").rename_axis("room").reset_index()


def metadata(folder=None) -> dict:
    """How the data was generated (seed, range, story day) plus rooms, units and zones."""
    return json.loads((_folder(folder) / "metadata.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------ derived values
def with_vpd(frame: pd.DataFrame) -> pd.DataFrame:
    """Add "{room}_vpd" columns (kPa) for the indoor rooms to a `wide()` frame."""
    out = frame.copy()
    for room in INDOOR_ROOMS:
        t, rh = out[f"{room}_temperature"], out[f"{room}_humidity"]
        out[f"{room}_vpd"] = [round(vpd_kpa(a, b), 3) for a, b in zip(t, rh)]
    return out


def pressure_change_3h(frame: pd.DataFrame) -> pd.Series:
    """Balcony pressure now minus 3 hours earlier (hPa), from a `wide()` frame."""
    pressure = frame["balcony_pressure"]
    return (pressure - pressure.shift(freq="3h").reindex(pressure.index)).rename("pressure_change_3h")


def status(metric: str, value: float, room: str | None = None) -> dict:
    """Status word, level and advice for one value, e.g. status("co2", 1380)."""
    zone = pressure_tendency(value) if metric == "pressure_change_3h" else zone_for(metric, value, room)
    if zone is None:
        return {"status": None, "level": "info", "advice": ""}
    return {"status": zone.label, "level": zone.level, "advice": zone.advice}
