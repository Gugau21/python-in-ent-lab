"""Live page: a scenario replayed into a growing file, redrawn every few seconds."""
from datetime import datetime, timedelta

import streamlit as st

from app.charts import BLUE, ROOM_COLOURS, metric_chart
from app.comfort_section import render, series_for
from app.data import DISPLAY_UNITS, METRIC_NAMES, ROOT, ordered_metrics, read_latest, relative, to_frame
from app.stories import room_lines, series
from scenarios import LOCAL, SCENARIOS, load_events

LIVE_DIR = ROOT / "output" / "live"
OUTDOOR_CHANGE = {"pressure": 2.0, "pm25": 5.0}  # more than sensor noise

# Newest first: the replay that is running now is the one you want to watch.
files = sorted(LIVE_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
if not files:
    st.header("Live replay")
    st.info("No live file yet. Start a replay in a second terminal, then this page "
            "follows it:\n\n"
            "```\nuv run simulate.py --scenario office_day --speed 60 --reset\n```\n\n"
            "`uv run simulate.py --list` shows every scenario.")
    st.stop()

with st.sidebar:
    labels = [relative(f) for f in files]
    wanted = st.query_params.get("file")
    path = st.selectbox("Live file", files, format_func=relative,
                        index=labels.index(wanted) if wanted in labels else 0)
    interval = st.slider("Refresh every (s)", 1, 10, 1)

scenario = SCENARIOS.get(path.stem)
zone = scenario.start.tzinfo if scenario else LOCAL
st.header(scenario.title if scenario else f"Live: {relative(path)}")
if scenario:
    st.markdown(scenario.story)


@st.fragment(run_every=interval)
def live() -> None:
    records, error = read_latest(path, st.session_state)
    if error:
        st.warning(f"Showing the last valid data. Latest read failed: {error}")
    if not records:
        st.info("Waiting for the first readings…")
        return
    frame = to_frame(records, zone)
    now = frame["time"].max()
    events = load_events(path)

    if scenario:
        end = scenario.start + timedelta(minutes=scenario.minutes - 1)
        done = (now - scenario.start).total_seconds() / 60 + 1
        st.progress(min(1.0, done / scenario.minutes),
                    text=f"Simulated time {now:%H:%M} · {int(done)} of {scenario.minutes} minutes")
    else:
        end = None
    if events:
        last = datetime.fromisoformat(events[-1]["time"]).astimezone(zone)
        st.caption(f"Latest event at {last:%H:%M}: **{events[-1]['label']}**")

    # Latest value and change over the last 10 simulated minutes, per indoor room.
    rooms = sorted(r for r in frame["room"].unique() if r != "balcony") or ["balcony"]
    for room in rooms:
        metrics = ordered_metrics(set(frame.loc[frame["room"] == room, "metric"]))
        # A fixed grid, so the same metric sits in the same column for every room.
        tiles = st.columns(5)  # a name and up to four metrics
        tiles[0].markdown(f"**{room.capitalize()}**")
        for tile, metric in zip(tiles[1:], metrics, strict=False):
            values = series(frame, room, metric)["value"]
            unit = DISPLAY_UNITS[metric]
            digits = 0 if metric == "co2" else 1
            delta = values.iloc[-1] - values.iloc[-11] if len(values) > 10 else None
            tile.metric(METRIC_NAMES[metric], f"{values.iloc[-1]:.{digits}f} {unit}",
                        None if delta is None else f"{delta:+.1f} in 10 min",
                        delta_color="inverse" if metric in {"co2", "smoke", "pm25"} else "off")

    # Outdoor-only metrics get a chart once they actually change (a weather front).
    indoor = set(frame.loc[frame["room"] != "balcony", "metric"])
    outdoor = frame[frame["room"] == "balcony"]
    changing = {m for m, values in outdoor.groupby("metric")["value"]
                if values.max() - values.min() > OUTDOOR_CHANGE.get(str(m), 0)}
    metrics = ordered_metrics(indoor | changing)
    charts = []
    for metric in metrics:
        chart = metric_chart(room_lines(frame, metric), metric, events, zone, height=280)
        if scenario:
            # A fixed time axis lets the line grow across the chart as the replay runs.
            chart.update_xaxes(range=[scenario.start, end])
        charts.append(chart)
    for row in range(0, len(charts), 2):
        pairs = list(zip(metrics, charts, strict=False))[row:row + 2]
        for column, (metric, chart) in zip(st.columns(2), pairs, strict=False):
            column.plotly_chart(chart, width="stretch", key=f"live-{metric}")

    comfort_rooms = {room: (room.capitalize(), ROOM_COLOURS.get(room, BLUE)) for room in rooms
                     if room != "balcony"}
    render(series_for(frame, comfort_rooms), [("Live", frame)], events, zone, key="live",
           live=True)


live()
