"""Streamlit dashboard: watch a readings file and try calibration interactively.

    uv run streamlit run dashboard.py

The page re-reads the chosen file every few seconds, so rows appended by
simulate.py (or any other writer) appear without a manual reload. All parsing,
calibration and statistics go through the same functions as run.py.
"""
import csv
import io
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analysis import explore_data, summarise_by_series
from processing import process_readings
from readers import read_data

HERE = Path(__file__).resolve().parent
SUFFIX_FORMAT = {".csv": "csv", ".json": "json", ".jsonl": "jsonl"}
UNITS = {"temperature": "°C", "humidity": "%", "pressure": "hPa"}

# Fixed colours by role (validated reference palette, slots 1-2): a room keeps
# its colour whatever is selected, and raw data is always a neutral grey.
ROOM_COLOURS = ["#257de0", "#f47230"]
RAW_COLOUR = "#8c8c8c"
CALIBRATED_COLOUR = "#257de0"


def candidate_files() -> list[Path]:
    """Offer the live file first (if the simulator made one), then the fixtures."""
    live = sorted((HERE / "output" / "live").glob("*.csv"))
    fixtures = [HERE / "data" / name
                for name in ("readings.csv", "readings.json", "readings.jsonl",
                             "tiny.csv", "broken.csv")]
    return [p for p in live + fixtures if p.exists()]


@st.cache_data(show_spinner=False)
def load(path: str, file_format: str, mtime_ns: int, size: int) -> list[dict]:
    """Read the file; mtime and size are only cache keys, so a change re-reads it."""
    return read_data(Path(path), file_format)


def read_latest(path: Path) -> tuple[list[dict], str | None]:
    """Return records and an error message; keep the last good data on failure.

    A writer may be halfway through a line when we look, and a file may be
    genuinely broken. Either way the page shows the error and the last valid
    snapshot instead of an empty dashboard.
    """
    key = f"good:{path}"
    try:
        stat = path.stat()
        records = load(str(path), SUFFIX_FORMAT[path.suffix], stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError) as error:
        # Show the project-relative path, not the full path on this computer.
        message = str(error).replace(str(path), path.relative_to(HERE).as_posix())
        return st.session_state.get(key, []), message
    st.session_state[key] = records
    return records, None


def to_frame(records: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(records, columns=["time", "room", "sensor_id", "metric",
                                           "value", "unit"])
    frame["time"] = pd.to_datetime(frame["time"], utc=True)
    return frame


def query_float(name: str, default: float, low: float, high: float) -> float:
    """Optional starting value from the URL, e.g. ?scale=1.05&offset=1.5."""
    try:
        return min(high, max(low, float(st.query_params.get(name, default))))
    except ValueError:
        return default


def query_index(name: str, options: list, default: int = 0) -> int:
    """Index of the option named in the URL (e.g. ?file=data/broken.csv), else default."""
    wanted = st.query_params.get(name)
    labels = [str(o.relative_to(HERE).as_posix()) if isinstance(o, Path) else o for o in options]
    return labels.index(wanted) if wanted in labels else default


def fmt(value: float | None, unit: str) -> str:
    return "—" if value is None else f"{value:.2f} {unit}"


def style(fig: go.Figure, unit: str, height: int = 360) -> go.Figure:
    """Recessive axes, one y-axis, hover crosshair, legend on top."""
    fig.update_layout(
        height=height, margin={"l": 10, "r": 10, "t": 30, "b": 10},
        hovermode="x unified", legend={"orientation": "h", "y": 1.12, "x": 0},
        yaxis_title=unit, xaxis_title=None,
    )
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zeroline=False)
    return fig


def calibration_chart(raw: list[dict], calibrated: list[dict], unit: str,
                      applied: bool) -> go.Figure:
    fig = go.Figure()
    raw_frame = to_frame(raw)
    fig.add_trace(go.Scatter(
        x=raw_frame["time"], y=raw_frame["value"], name="Raw",
        mode="lines+markers", line={"color": RAW_COLOUR, "width": 2, "dash": "dot"},
        marker={"size": 8}))
    if applied:
        cal_frame = to_frame(calibrated)
        fig.add_trace(go.Scatter(
            x=cal_frame["time"], y=cal_frame["value"], name="Calibrated",
            mode="lines+markers", line={"color": CALIBRATED_COLOUR, "width": 2},
            marker={"size": 8}))
    return style(fig, unit)


def rooms_chart(frame: pd.DataFrame, metric: str, rooms: list[str]) -> go.Figure:
    """One metric, every room, one shared axis (never mix metrics on one axis)."""
    fig = go.Figure()
    subset = frame[frame["metric"] == metric]
    for index, room in enumerate(rooms):
        series = subset[subset["room"] == room]
        if series.empty:
            continue
        fig.add_trace(go.Scatter(
            x=series["time"], y=series["value"],
            name=f"{room} ({series['sensor_id'].iloc[0]})", mode="lines+markers",
            line={"color": ROOM_COLOURS[index % len(ROOM_COLOURS)], "width": 2},
            marker={"size": 8}))
    return style(fig, UNITS[metric], height=280)


def to_csv(records: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["time", "room", "sensor_id", "metric",
                                                "value", "unit"])
    writer.writeheader()
    writer.writerows(records)
    return buffer.getvalue().encode("utf-8")


# ---------------------------------------------------------------- page layout
st.set_page_config(page_title="Room sensors", page_icon="🌡️", layout="wide")
st.title("Room sensors — live calibration")

with st.sidebar:
    st.header("Source")
    files = candidate_files()
    path = st.selectbox("File", files, index=query_index("file", files),
                        format_func=lambda p: p.relative_to(HERE).as_posix())
    live = st.toggle("Live refresh", value=True)
    interval = st.slider("Refresh every (s)", 1, 10, 2, disabled=not live)
    if not (HERE / "output" / "live").exists():
        st.caption("No live file yet. Start one with `uv run simulate.py`.")

records, error = read_latest(path)
if not records and error:
    st.error(error)
    st.stop()

series_keys = sorted({(r["room"], r["sensor_id"], r["metric"]) for r in records})
rooms = sorted({key[0] for key in series_keys})
metrics = sorted({key[2] for key in series_keys})

with st.sidebar:
    st.header("Series")
    room = st.selectbox("Room", rooms)
    sensors = sorted({k[1] for k in series_keys if k[0] == room})
    sensor_id = st.selectbox("Sensor", sensors)
    metric_options = sorted({k[2] for k in series_keys if k[:2] == (room, sensor_id)})
    # Default to temperature, the series config/example.json calibrates.
    metric = st.selectbox("Metric", metric_options,
                          index=query_index("metric", metric_options,
                                            metric_options.index("temperature")
                                            if "temperature" in metric_options else 0))

    st.header("Calibration  y = scale·x + offset")
    enabled = st.checkbox("Apply calibration", value=True)
    scale = st.slider("Scale", 0.90, 1.10, query_float("scale", 1.02, 0.90, 1.10), 0.005,
                      disabled=not enabled)
    offset = st.slider("Offset", -3.0, 3.0, query_float("offset", -0.4, -3.0, 3.0), 0.05,
                       disabled=not enabled)


@st.fragment(run_every=interval if live else None)
def body() -> None:
    """Only this part re-runs on the timer; the sidebar keeps its state."""
    records, error = read_latest(path)
    if error:
        st.warning(f"Showing the last valid data. Latest read failed: {error}")

    selection = {"room": room, "sensor_id": sensor_id, "metric": metric}
    calibration = {"enabled": enabled, "scale": scale, "offset": offset}
    raw_result = process_readings(records, selection, {"enabled": False})
    result = process_readings(records, selection, calibration)
    unit = UNITS[metric]
    raw_sum, cal_sum = raw_result["summary"], result["summary"]
    overview = explore_data(records)

    # Headline numbers: the latest value matters most on a live page.
    cols = st.columns(4)
    latest = result["readings"][-1]["value"] if result["readings"] else None
    previous = result["readings"][-2]["value"] if len(result["readings"]) > 1 else None
    delta = None if latest is None or previous is None else f"{latest - previous:+.2f} {unit}"
    cols[0].metric(f"Latest {metric}", fmt(latest, unit), delta)
    cols[1].metric("Mean (selected)", fmt(cal_sum["mean"], unit),
                   None if not enabled or raw_sum["mean"] is None
                   else f"{cal_sum['mean'] - raw_sum['mean']:+.2f} vs raw",
                   delta_color="off")
    cols[2].metric("Records in file", overview["record_count"])
    end = overview["time_end"]
    cols[3].metric("Last reading (UTC)", end[11:19] if end else "—")

    left, right = st.columns([3, 2])
    with left:
        st.subheader(f"{room} / {sensor_id} / {metric}: raw vs calibrated")
        st.plotly_chart(calibration_chart(raw_result["readings"], result["readings"],
                                          unit, enabled), width="stretch")
    with right:
        st.subheader("Summary")
        table = pd.DataFrame({"Raw": raw_sum, "Calibrated": cal_sum} if enabled
                             else {"Raw": raw_sum})
        st.dataframe(table, width="stretch")
        st.download_button("Download calibrated CSV", to_csv(result["readings"]),
                           file_name=f"calibrated_{room}_{metric}.csv",
                           mime="text/csv", disabled=not result["readings"])

    st.subheader("All rooms, one metric at a time")
    tabs = st.tabs([f"{m} ({UNITS[m]})" for m in metrics])
    frame = to_frame(records)
    for tab, each in zip(tabs, metrics, strict=True):
        with tab:
            st.plotly_chart(rooms_chart(frame, each, rooms), width="stretch",
                            key=f"rooms-{each}")

    with st.expander("Raw series statistics (uncalibrated)"):
        rows = [{"room": s["room"], "sensor": s["sensor_id"], "metric": s["metric"],
                 "unit": s["unit"], **s["summary"]} for s in summarise_by_series(records)]
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    with st.expander("Raw records (newest first)"):
        st.dataframe(frame.sort_values("time", ascending=False), width="stretch",
                     hide_index=True)


body()
