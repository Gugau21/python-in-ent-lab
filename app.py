"""Live dashboard for the flat's sensors.

    uv run simulate.py               # terminal 1: writes live/*.jsonl
    uv run streamlit run app.py      # terminal 2: this dashboard
"""
from pathlib import Path

import pandas as pd
import streamlit as st

from dashboard import charts
from dashboard.data import LiveStore, window
from home.catalog import (
    CO2_ZONES,
    INDOOR_ROOMS,
    METRICS,
    PM25_ZONES,
    PRESSURE_FALLING_FAST,
    ROOMS,
    SMOKE_ALARM,
    SMOKE_PREALARM,
    VPD_ZONES,
    ZONES,
    zone_for,
)
from home.psychro import vpd_kpa

st.set_page_config(page_title="Flat sensors · live", page_icon=":material/sensors:", layout="wide")

WINDOWS = {"1 h": 1.0, "6 h": 6.0, "24 h": 24.0, "48 h": 48.0, "All": None}
BADGE = {"good": "green", "warning": "orange", "serious": "orange", "critical": "red", "info": "gray"}
# Rising CO₂, smoke or PM2.5 is bad news; for the rest a change is just a change.
DELTA_COLOR = {"co2": "inverse", "smoke": "inverse", "pm25": "inverse"}


@st.cache_resource
def get_store(folder: str) -> LiveStore:
    return LiveStore(Path(folder))


# ------------------------------------------------------------------ sidebar
def sidebar_controls() -> None:
    sb = st.sidebar
    sb.pills(
        "Rooms", list(ROOMS), format_func=lambda k: ROOMS[k].label,
        selection_mode="multi", default=list(ROOMS), key="rooms",
    )
    sb.pills(
        "Metrics", list(METRICS), format_func=lambda k: METRICS[k].label,
        selection_mode="multi", default=list(METRICS), key="metrics",
    )
    sb.segmented_control("Time window", list(WINDOWS), default="6 h", key="window")
    sb.toggle("Show story events on charts", value=True, key="show_events")
    sb.divider()
    sb.toggle("Live updates", value=True, key="auto")
    sb.select_slider("Refresh every", options=[1, 2, 5, 10], value=2, format_func=lambda s: f"{s} s", key="every")
    with sb.expander("Data source"):
        st.text_input("Simulator output folder", value="live", key="folder")


def selected_rooms() -> list[str]:
    return st.session_state.get("rooms") or []


def selected_metrics() -> list[str]:
    return st.session_state.get("metrics") or []


def hours() -> float | None:
    return WINDOWS.get(st.session_state.get("window") or "6 h", 6.0)


def live(body) -> None:
    """Run `body` as a fragment that re-runs on its own while live updates are on."""
    every = st.session_state.get("every", 2) if st.session_state.get("auto", True) else None
    st.fragment(run_every=every)(body)()


def load() -> tuple[LiveStore, dict[str, pd.DataFrame], dict]:
    store = get_store(st.session_state.get("folder", "live"))
    return store, store.refresh(), store.status()


def visible_events(store: LiveStore, frames: dict[str, pd.DataFrame], rooms: list[str]) -> pd.DataFrame:
    events = store.events()
    if not st.session_state.get("show_events", True) or events.empty or not frames:
        return events.iloc[0:0]
    start = min(f.index.min() for f in frames.values())
    end = max(f.index.max() for f in frames.values())
    keep = events["room"].isin(rooms) & (events["time"] >= start) & (events["time"] <= end)
    return events[keep]


def latest_values(frames: dict[str, pd.DataFrame]) -> dict[str, dict[str, float]]:
    out = {}
    for room, frame in frames.items():
        last = frame.ffill().iloc[-1] if not frame.empty else pd.Series(dtype=float)
        out[room] = {k: float(v) for k, v in last.items() if pd.notna(v)}
    return out


def sidebar_status() -> None:
    store, frames, status = load()
    if not status:
        st.warning("No simulator output yet. Start it with `uv run simulate.py`.")
        return
    sim_time = pd.Timestamp(status["sim_time"])
    state = status.get("state", "running")
    st.markdown(f"### {sim_time:%H:%M} <span style='color:#9c9c9c;font-size:0.9rem'>{sim_time:%a %d %b}</span>", unsafe_allow_html=True)
    st.caption(
        f"**{status.get('scenario_title', '')}** · speed ×{status.get('speed', 0):g} · "
        + ("simulator running" if state == "running" else ":red[simulator stopped]")
    )
    now = status.get("now", {})
    if now:
        notes = ", ".join(now.get("notes", []))
        st.markdown(f"Resident is {now.get('resident', '…')}" + (f"; {notes}." if notes else "."))


def alerts(latest: dict[str, dict[str, float]], frames: dict[str, pd.DataFrame]) -> None:
    messages = []
    smoke = latest.get("kitchen", {}).get("smoke", 0.0)
    if smoke >= SMOKE_ALARM:
        messages.append(("error", f"Smoke alarm in the kitchen: {smoke:.1f} % obs/m.", ":material/local_fire_department:"))
    elif smoke >= SMOKE_PREALARM:
        messages.append(("warning", f"Smoke building up in the kitchen: {smoke:.1f} % obs/m.", ":material/warning:"))
    for room in INDOOR_ROOMS:
        co2 = latest.get(room, {}).get("co2")
        if co2 is not None and co2 >= CO2_ZONES[-1].low:
            messages.append(("warning", f"{ROOMS[room].label}: CO₂ {co2:,.0f} ppm. Open a window.", ":material/air:"))
    if "balcony" in frames and "pressure" in frames["balcony"]:
        change = charts.pressure_change(frames["balcony"]["pressure"].dropna())
        if len(change) and change.iloc[-1] <= PRESSURE_FALLING_FAST:
            messages.append(("info", f"Pressure falling fast ({change.iloc[-1]:+.1f} hPa in 3 h): storm likely.", ":material/thunderstorm:"))
    for kind, text, icon in messages:
        getattr(st, kind)(text, icon=icon)


# -------------------------------------------------------------------- pages
def page_now() -> None:
    st.title("Every sensor right now")
    st.caption("The latest reading from each sensor, with the selected time window as a sparkline and the change over the last hour.")

    def body():
        store, frames, status = load()
        if not frames:
            st.info("Waiting for readings…")
            return
        latest = latest_values(frames)
        alerts(latest, frames)
        rooms = [r for r in selected_rooms() if r in frames]
        metrics = selected_metrics()
        if not rooms:
            st.info("Pick at least one room in the sidebar.")
            return
        cols = st.columns(len(rooms))
        for col, room in zip(cols, rooms):
            frame = window(frames[room], hours())
            with col.container(border=True):
                st.subheader(ROOMS[room].label + (" · outdoor" if ROOMS[room].outdoor else ""), anchor=False)
                for metric in ROOMS[room].metrics:
                    if metric not in metrics or metric not in frame:
                        continue
                    m = METRICS[metric]
                    series = frame[metric].dropna()
                    if series.empty:
                        continue
                    value = series.iloc[-1]
                    hour_ago = series[series.index <= series.index[-1] - pd.Timedelta(hours=1)]
                    delta = None if hour_ago.empty else value - hour_ago.iloc[-1]
                    spark = series.resample("10min").mean().dropna() if len(series) > 120 else series
                    st.metric(
                        f"{m.label} ({m.display_unit})",
                        f"{value:,.{m.decimals}f}",
                        delta=None if delta is None else f"{delta:+,.{m.decimals}f} in 1 h",
                        delta_color=DELTA_COLOR.get(metric, "off"),
                        chart_data=spark.round(m.decimals).tolist(),
                        chart_type="line",
                        border=False,
                    )
                    zones = ZONES.get(metric)
                    if zones and metric != "pressure" and not ROOMS[room].outdoor:
                        zone = zone_for(zones, value)
                        st.badge(zone.label, color=BADGE[zone.status])
                    st.caption(f"{hours_label()}: {series.min():,.{m.decimals}f} to {series.max():,.{m.decimals}f} {m.display_unit}")

    live(body)


def hours_label() -> str:
    h = hours()
    return "All data" if h is None else f"Last {h:g} h"


def page_plan() -> None:
    st.title("Room plan")
    st.caption("Every room coloured by the chosen metric. Grey rooms have no sensor. Point at a room for all its readings.")
    st.segmented_control(
        "Colour rooms by", ["temperature", "humidity", "co2"], format_func=lambda k: METRICS[k].label,
        default="temperature", key="plan_metric",
    )

    def body():
        store, frames, status = load()
        if not frames:
            st.info("Waiting for readings…")
            return
        latest = latest_values(frames)
        alerts(latest, frames)
        metric = st.session_state.get("plan_metric") or "temperature"
        left, right = st.columns([4, 1])
        left.plotly_chart(charts.floor_plan(latest, metric, status.get("now", {})), width="stretch", key="plan_chart")
        with right:
            if metric == "temperature":
                st.markdown("**Colour scale**  \nBlue: below 21 °C  \nGrey: about 21 °C  \nRed: above 21 °C")
            elif metric == "humidity":
                st.markdown("**Colour scale**  \nDarker blue: more humid  \nComfortable: 30 to 60 %")
            else:
                for zone in CO2_ZONES:
                    st.badge(f"{zone.label}", color=BADGE[zone.status])
            outdoor = latest.get("balcony", {})
            if outdoor:
                st.metric("Outdoor", f"{outdoor.get('temperature', float('nan')):.1f} °C", border=True)

    live(body)


def page_trends() -> None:
    st.title("Every reading")
    st.caption("Each metric over time for the selected rooms. Shaded bands say what the numbers mean; dashed lines mark what happened in the flat.")

    def body():
        store, frames, status = load()
        if not frames:
            st.info("Waiting for readings…")
            return
        alerts(latest_values(frames), frames)
        rooms = [r for r in selected_rooms() if r in frames]
        shown = {r: charts.thin(window(frames[r], hours()), hours()) for r in rooms}
        events = visible_events(store, shown, rooms)
        drawn = 0
        for metric in selected_metrics():
            with_metric = {r: f for r, f in shown.items() if metric in f.columns}
            if not with_metric:
                continue
            ev = events[events["room"].isin(list(with_metric))]
            st.plotly_chart(charts.trend(metric, with_metric, ev), width="stretch", key=f"trend_{metric}")
            drawn += 1
        if not drawn:
            st.info("None of the selected rooms measures the selected metrics.")

    live(body)


def page_barometer() -> None:
    st.title("Barometer")
    st.caption("Air pressure on the balcony and how fast it changes. A fast fall usually means a front with rain or wind is on its way.")

    def body():
        store, frames, status = load()
        balcony = frames.get("balcony")
        if balcony is None or "pressure" not in balcony:
            st.info("Waiting for balcony pressure readings…")
            return
        pressure = window(balcony, hours() if (hours() or 99) >= 12 else 12)["pressure"].dropna()
        change = charts.pressure_change(pressure)
        last_change = float(change.iloc[-1]) if len(change) else 0.0
        a, b, c = st.columns(3)
        a.metric("Pressure now", f"{pressure.iloc[-1]:,.1f} hPa", border=True)
        b.metric("Change in 3 h", f"{last_change:+.1f} hPa", delta=f"{last_change:+.1f} hPa", delta_color="normal", border=True)
        c.metric("Tendency", charts.pressure_tendency(last_change).split(":")[0], border=True,
                 help=charts.pressure_tendency(last_change))
        st.caption(charts.pressure_tendency(last_change))
        ev = visible_events(store, {"balcony": pressure.to_frame()}, ["balcony"])
        st.plotly_chart(charts.barometer(pressure, ev), width="stretch", key="barometer_chart")

    live(body)


def page_vpd() -> None:
    st.title("VPD comfort zone")
    st.caption("Vapour-pressure deficit from each room's paired temperature and humidity: how strongly the air pulls moisture from skin and plants.")
    a, b = st.columns([1, 1])
    a.segmented_control("View", ["Heatmap", "Timeline"], default="Heatmap", key="vpd_view")
    b.toggle("Show last-hour movement trail", value=True, key="vpd_trail")

    def body():
        store, frames, status = load()
        rooms = [r for r in selected_rooms() if r in frames and not ROOMS[r].outdoor]
        if not rooms:
            st.info("Pick at least one indoor room in the sidebar.")
            return
        chosen = {r: frames[r] for r in rooms}
        left, right = st.columns([3, 1])
        if (st.session_state.get("vpd_view") or "Heatmap") == "Heatmap":
            fig = charts.vpd_heatmap({r: window(f, 1.0) for r, f in chosen.items()}, 60 if st.session_state.get("vpd_trail") else None)
        else:
            shown = {r: charts.thin(window(f, hours()), hours()) for r, f in chosen.items()}
            fig = charts.vpd_timeline(shown, visible_events(store, shown, rooms))
        left.plotly_chart(fig, width="stretch", key="vpd_chart")
        with right:
            for room in rooms:
                last_hour = window(chosen[room], 1.0)[["temperature", "humidity"]].dropna()
                if last_hour.empty:
                    continue
                vpd = charts.vpd_series(last_hour)
                t, rh = last_hour.iloc[-1]
                zone = VPD_ZONES[charts.vpd_band_index(vpd_kpa(t, rh))]
                with st.container(border=True):
                    st.markdown(f"**{ROOMS[room].label}**")
                    st.metric("VPD", f"{vpd.iloc[-1]:.2f} kPa", label_visibility="collapsed")
                    st.badge(zone.label, color=BADGE[zone.status] if zone.status != "info" else "blue")
                    st.caption(f"{t:.1f} °C · {rh:.0f} % RH · 1 h: {vpd.min():.2f} to {vpd.max():.2f}")
            with st.container(border=True):
                st.markdown("**Indoor comfort bands (kPa)**")
                for zone in VPD_ZONES:
                    low = "" if zone.low == float("-inf") else f"{zone.low:g}"
                    high = "" if zone.high == float("inf") else f"{zone.high:g}"
                    rng = f"< {high}" if not low else (f"> {low}" if not high else f"{low} to {high}")
                    st.markdown(f"{zone.label} · {rng}")
                st.caption("Tetens: VPD = SVP(T) × (1 − RH/100). Pressure does not affect VPD.")

    live(body)


def page_data() -> None:
    st.title("Data and events")
    st.caption("The same numbers as a table, the story events, and a CSV download of the selected window.")

    def body():
        store, frames, status = load()
        if not frames:
            st.info("Waiting for readings…")
            return
        latest = latest_values(frames)
        rows = []
        for room in selected_rooms():
            for metric, value in latest.get(room, {}).items():
                zones = ZONES.get(metric)
                rows.append({
                    "Room": ROOMS[room].label,
                    "Metric": METRICS[metric].label,
                    "Value": round(value, METRICS[metric].decimals),
                    "Unit": METRICS[metric].display_unit,
                    "Zone": zone_for(zones, value).label if zones else "",
                })
        st.subheader("Latest readings", anchor=False)
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.subheader("Story events", anchor=False)
        events = store.events()
        st.dataframe(events.sort_values("time", ascending=False), hide_index=True, width="stretch")
        st.caption(f"{sum(len(f) for f in frames.values()):,} timestamps read from `{store.readings_path}`; PM2.5 guideline per WHO: {PM25_ZONES[0].high:g} µg/m³.")

    live(body)

    def download():
        store, frames, _ = load()
        parts = []
        for room in selected_rooms():
            if room in frames:
                part = window(frames[room], hours()).copy()
                part.insert(0, "room", room)
                parts.append(part)
        if parts:
            csv = pd.concat(parts).reset_index().to_csv(index=False).encode("utf-8")
            st.download_button("Download selected window as CSV", csv, "readings.csv", "text/csv")

    download()


sidebar_controls()
with st.sidebar:
    live(sidebar_status)

pages = st.navigation(
    [
        st.Page(page_now, title="Right now", icon=":material/sensors:", default=True),
        st.Page(page_plan, title="Room plan", icon=":material/floor:", url_path="plan"),
        st.Page(page_trends, title="Every reading", icon=":material/show_chart:", url_path="trends"),
        st.Page(page_barometer, title="Barometer", icon=":material/compress:", url_path="barometer"),
        st.Page(page_vpd, title="VPD comfort", icon=":material/water_drop:", url_path="vpd"),
        st.Page(page_data, title="Data & events", icon=":material/table:", url_path="data"),
    ]
)
pages.run()
