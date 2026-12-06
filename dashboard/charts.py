"""Plotly figure builders. Pure functions: data in, figure out."""
from math import inf

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from home.catalog import (
    METRICS,
    PRESSURE_FALLING_FAST,
    PRESSURE_ZONES,
    ROOMS,
    SMOKE_ALARM,
    SMOKE_PREALARM,
    VPD_ZONES,
    ZONES,
    zone_for,
)
from home.psychro import vpd_kpa

# Dark-mode steps of the reference categorical palette, fixed per room so a
# room keeps its colour whatever the filter.
ROOM_COLORS = {"office": "#338ced", "bedroom": "#e76624", "kitchen": "#00a888", "balcony": "#d28e05"}
STATUS_COLORS = {
    "good": "#0aac23",
    "warning": "#fbb315",
    "serious": "#f18a59",
    "critical": "#dc3c3d",
    "info": "#9c9c9c",
}
VPD_COLORS = ["#1f4f8a", "#1b6b66", "#1f6b35", "#7a6420", "#7a2a2b"]
INK = "#efefef"
INK_2 = "#9c9c9c"
GRID = "#303030"
AXIS = "#474747"
SURFACE = "#191919"
RISING, FALLING = "#338ced", "#eb6263"
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def base_layout(fig: go.Figure, height: int, revision: str) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=36, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=INK_2, size=12),
        hoverlabel=dict(bgcolor="#262626", bordercolor=AXIS, font=dict(color=INK, family=FONT)),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0, font=dict(color=INK_2)),
        uirevision=revision,  # keeps zoom/pan while live data streams in
    )
    fig.update_xaxes(showgrid=True, gridcolor=GRID, linecolor=AXIS, zeroline=False, tickfont=dict(color=INK_2))
    fig.update_yaxes(showgrid=True, gridcolor=GRID, linecolor=AXIS, zeroline=False, tickfont=dict(color=INK_2))
    return fig


def thin(frame: pd.DataFrame, hours: float | None) -> pd.DataFrame:
    """Fewer points for long windows: the screen has only so many pixels."""
    if frame.empty:
        return frame
    span_h = (frame.index.max() - frame.index.min()).total_seconds() / 3600
    if span_h > 12:
        return frame.resample("5min").mean()
    if span_h > 3:
        return frame.resample("2min").mean()
    return frame


def _mix(hex_a: str, hex_b: str, share_a: float) -> str:
    a = np.array([int(hex_a[i : i + 2], 16) for i in (1, 3, 5)])
    b = np.array([int(hex_b[i : i + 2], 16) for i in (1, 3, 5)])
    c = np.clip(a * share_a + b * (1 - share_a), 0, 255).astype(int)
    return "#" + "".join(f"{v:02x}" for v in c)


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


def _event_lines(fig: go.Figure, events: pd.DataFrame, y_top: float, row=None) -> None:
    """Dashed line per story event. Labels only when they have room to breathe."""
    if events.empty:
        return
    # Events within 10 minutes of each other share one line and one label.
    merged: list[tuple[pd.Timestamp, list[str]]] = []
    for _, event in events.sort_values("time").iterrows():
        if merged and event["time"] - merged[-1][0] <= pd.Timedelta(minutes=10):
            merged[-1][1].append(event["label"])
        else:
            merged.append((event["time"], [event["label"]]))
    span = events["time"].max() - events["time"].min()
    labelled = len(merged) <= 14 and span <= pd.Timedelta(hours=14)
    kwargs = {"row": row, "col": 1} if row else {}
    for when, labels in merged:
        fig.add_vline(x=when, line={"color": INK_2, "width": 1, "dash": "dash"}, opacity=0.6, **kwargs)
        if labelled:
            fig.add_annotation(
                x=when, y=1, yref="y domain" if row else "paper",
                text=" / ".join(labels), textangle=-90, showarrow=False,
                xanchor="right", yanchor="top", font={"size": 10, "color": INK_2}, **kwargs,
            )
    # Hover targets along the top edge so the story is readable at any zoom.
    fig.add_trace(
        go.Scatter(
            x=[w for w, _ in merged], y=[y_top] * len(merged), cliponaxis=False,
            mode="markers", marker={"symbol": "triangle-down", "size": 9, "color": INK_2},
            hovertext=[" / ".join(labels) for _, labels in merged], hoverinfo="text",
            showlegend=False, name="events",
        ),
        **kwargs,
    )


# --------------------------------------------------------------- trend charts
def trend(metric: str, frames: dict[str, pd.DataFrame], events: pd.DataFrame, height=320) -> go.Figure:
    m = METRICS[metric]
    fig = go.Figure()
    lo, hi = inf, -inf
    for room, frame in frames.items():
        if metric not in frame or frame[metric].dropna().empty:
            continue
        series = frame[metric].dropna()
        lo, hi = min(lo, series.min()), max(hi, series.max())
        label = ROOMS[room].label + (" (outdoor)" if ROOMS[room].outdoor else "")
        fig.add_trace(
            go.Scatter(
                x=series.index, y=series.values, name=label, mode="lines",
                line=dict(color=ROOM_COLORS[room], width=2, dash="dot" if ROOMS[room].outdoor else "solid"),
                hovertemplate=f"%{{y:,.{m.decimals}f}} {m.display_unit}<extra>{label}</extra>",
            )
        )
    if lo == inf:
        return base_layout(fig, height, metric)

    # Axis range first, so zone bands can be clipped to what is visible.
    pad = max((hi - lo) * 0.08, 0.5)
    y0, y1 = lo - pad, hi + pad
    if metric == "co2":
        y0, y1 = 350, max(hi * 1.05, 1600)
    elif metric == "smoke":
        y0, y1 = 0, max(hi * 1.1, SMOKE_ALARM * 1.25)
    elif metric == "pm25":
        y0, y1 = 0, max(hi * 1.1, 40)
    elif metric == "humidity":
        y0, y1 = min(lo - 3, 25), max(hi + 3, 65)

    zones = ZONES.get(metric) if metric != "pressure" else None
    if zones:
        for zone in zones:
            if metric == "humidity" and zone.status != "good":
                continue  # outdoor air is always 'damp'; show only the indoor comfort band
            z0, z1 = max(zone.low, y0), min(zone.high, y1)
            if z0 >= z1:
                continue
            color = STATUS_COLORS[zone.status]
            fig.add_hrect(y0=z0, y1=z1, fillcolor=_rgba(color, 0.10), line_width=0, layer="below")
            fig.add_annotation(
                x=0, xref="paper", y=z0, yref="y", text=zone.label, showarrow=False,
                xanchor="left", yanchor="bottom", font=dict(size=10, color=INK_2),
            )
    if metric == "smoke":
        for level, text in ((SMOKE_PREALARM, "pre-alarm"), (SMOKE_ALARM, "alarm")):
            fig.add_hline(
                y=level, line=dict(color=INK_2, width=1, dash="dash"),
                annotation_text=f"{text} {level:g} % obs/m", annotation_position="top right",
                annotation_font=dict(size=10, color=INK_2),
            )
    _event_lines(fig, events, y1)
    fig.update_yaxes(range=[y0, y1], title=dict(text=m.display_unit, font=dict(color=INK_2)))
    fig.update_layout(hovermode="x unified", title=dict(text=f"{m.label} ({m.display_unit})", font=dict(color=INK, size=14), x=0, y=0.98, yanchor="top"))
    base_layout(fig, height, metric)
    fig.update_layout(margin=dict(t=64), legend=dict(y=1.02, x=0.25))
    return fig


# ----------------------------------------------------------------- floor plan
PLAN = {  # x0, y0, x1, y1 on a 12 x 10 grid
    "balcony": (0.0, 8.6, 12.0, 10.0),
    "living": (0.0, 4.0, 5.5, 8.4),
    "kitchen": (5.5, 4.0, 9.0, 8.4),
    "hall": (9.0, 0.0, 12.0, 8.4),
    "office": (0.0, 0.0, 4.2, 4.0),
    "bedroom": (4.2, 0.0, 9.0, 4.0),
}
UNMONITORED = {"living": "Living room", "hall": "Hall"}


def plan_fill(metric: str, value: float | None) -> str:
    neutral = "#2a2a2a"
    if value is None or np.isnan(value):
        return "#1e1e1e"
    if metric == "temperature":  # diverging: blue (cold) - grey (21 °C) - red (warm)
        t = max(-1.0, min(1.0, (value - 21.0) / 4.0))
        return _mix("#1757ac", neutral, -t) if t < 0 else _mix("#b23435", neutral, t)
    if metric == "humidity":  # sequential blue: drier = closer to the surface
        t = max(0.0, min(1.0, (value - 20) / 60))
        return _mix("#1b64be", neutral, t)
    zones = ZONES.get(metric)
    if zones:
        return _mix(STATUS_COLORS[zone_for(zones, value).status], neutral, 0.45)
    return neutral


def floor_plan(latest: dict[str, dict[str, float]], metric: str, status_now: dict, height=560) -> go.Figure:
    m = METRICS[metric]
    fig = go.Figure()
    windows = status_now.get("windows", {})
    heating = status_now.get("heating", {})
    where = status_now.get("where")
    hover_x, hover_y, hover_text = [], [], []
    for key, (x0, y0, x1, y1) in PLAN.items():
        values = latest.get(key, {})
        value = values.get(metric)
        outdoor = key == "balcony"
        fill = "#5b8fd6" if outdoor and metric not in values else plan_fill(metric, value)
        if key in UNMONITORED:
            fill = "#1e1e1e"
        fig.add_shape(type="rect", x0=x0, y0=y0, x1=x1, y1=y1, fillcolor=fill, line=dict(color="#d9d9d9", width=2), layer="below")
        name = UNMONITORED.get(key) or ROOMS[key].label
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        fig.add_annotation(x=x0 + 0.15, y=y1 - 0.12, text=name, showarrow=False, xanchor="left", yanchor="top",
                           font=dict(size=13, color=INK if key not in UNMONITORED else "#6b6b6b"))
        if key in UNMONITORED:
            fig.add_annotation(x=cx, y=cy, text="no sensor", showarrow=False, font=dict(size=12, color="#5b5b5b"))
            continue
        main = f"{values[metric]:,.{m.decimals}f} {m.display_unit}" if metric in values else "—"
        if outdoor:
            extra = [f"{values[k]:,.{METRICS[k].decimals}f} {METRICS[k].display_unit}" for k in ROOMS[key].metrics if k in values and k != metric]
            fig.add_annotation(x=x0 + 2.0, y=cy, text=f"<b>{main}</b>   " + "   ".join(extra), showarrow=False,
                               xanchor="left", font=dict(size=14, color=INK))
        else:
            fig.add_annotation(x=cx, y=cy + 0.25, text=f"<b>{main}</b>", showarrow=False, font=dict(size=30, color=INK))
            others = [f"{METRICS[k].label} {values[k]:,.{METRICS[k].decimals}f} {METRICS[k].display_unit}"
                      for k in ROOMS[key].metrics if k in values and k != metric]
            fig.add_annotation(x=cx, y=cy - 0.45, text="<br>".join(others), showarrow=False, yanchor="top",
                               font=dict(size=11, color="#cfcfcf"))
            badges = []
            if where == key:
                badges.append("● resident here")
            if windows.get(key):
                badges.append("window open" if windows[key] >= 0.5 else "window tilted")
            if heating.get(key):
                badges.append("radiator on")
            if badges:
                fig.add_annotation(x=x0 + 0.15, y=y0 + 0.12, text="  ·  ".join(badges), showarrow=False,
                                   xanchor="left", yanchor="bottom", font=dict(size=11, color=INK))
        hover_x.append(cx)
        hover_y.append(cy)
        hover_text.append(
            f"<b>{ROOMS[key].label}</b><br>"
            + "<br>".join(f"{METRICS[k].label}: {v:,.{METRICS[k].decimals}f} {METRICS[k].display_unit}" for k, v in values.items())
        )
    fig.add_trace(go.Scatter(x=hover_x, y=hover_y, mode="markers", marker=dict(size=60, opacity=0),
                             hovertext=hover_text, hoverinfo="text", showlegend=False))
    fig.update_xaxes(visible=False, range=[-0.1, 12.1], fixedrange=True)
    fig.update_yaxes(visible=False, range=[-0.1, 10.1], scaleanchor="x", fixedrange=True)
    base_layout(fig, height, "plan")
    fig.update_layout(margin=dict(l=0, r=0, t=0, b=0))
    return fig


# ------------------------------------------------------------------ barometer
def pressure_change(pressure: pd.Series) -> pd.Series:
    """hPa change over the previous 3 hours, on a 15-minute grid."""
    grid = pressure.resample("15min").mean()
    return (grid - grid.shift(freq="3h").reindex(grid.index)).dropna()


def barometer(pressure: pd.Series, events: pd.DataFrame, height=560) -> go.Figure:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.66, 0.34], vertical_spacing=0.10,
                        subplot_titles=("Pressure (hPa)", "Change over the previous 3 hours (hPa)"))
    smooth = pressure.resample("5min").mean().dropna()
    lo, hi = smooth.min(), smooth.max()
    y0, y1 = min(lo - 3, 995), max(hi + 3, 1025)
    for i, zone in enumerate(PRESSURE_ZONES):
        z0, z1 = max(zone.low, y0), min(zone.high, y1)
        if z0 >= z1:
            continue
        if i % 2 == 0:
            fig.add_hrect(y0=z0, y1=z1, fillcolor="rgba(255,255,255,0.05)", line_width=0, layer="below", row=1, col=1)
        fig.add_annotation(x=1, xref="x domain", y=z1, yref="y", text=zone.label, showarrow=False,
                           xanchor="right", yanchor="top", font=dict(size=11, color=INK_2), row=1, col=1)
    fig.add_trace(go.Scatter(x=smooth.index, y=smooth.values, mode="lines", name="Pressure",
                             line=dict(color=RISING, width=2), hovertemplate="%{y:.1f} hPa<extra></extra>"), row=1, col=1)
    change = pressure_change(pressure)
    fig.add_trace(go.Bar(x=change.index, y=change.values, name="3-hour change",
                         marker=dict(color=[RISING if v >= 0 else FALLING for v in change.values], line_width=0),
                         hovertemplate="%{y:+.1f} hPa in 3 h<extra></extra>", showlegend=False), row=2, col=1)
    fig.add_hline(y=PRESSURE_FALLING_FAST, line=dict(color=INK_2, width=1, dash="dash"), row=2, col=1)
    fig.add_annotation(x=0, xref="x2 domain", y=PRESSURE_FALLING_FAST, yref="y2",
                       text=f"falling fast: {abs(PRESSURE_FALLING_FAST):g} hPa in 3 h", showarrow=False,
                       xanchor="left", yanchor="top", font=dict(size=10, color=INK_2))
    _event_lines(fig, events, y1, row=1)
    span = max(5.0, float(np.nanmax(np.abs(change.values))) * 1.15) if len(change) else 5.0
    fig.update_yaxes(range=[y0, y1], row=1, col=1)
    fig.update_yaxes(range=[-span, span], row=2, col=1)
    base_layout(fig, height, "barometer")
    fig.update_layout(showlegend=False, hovermode="x unified", bargap=0.15, margin=dict(t=30))
    fig.update_annotations(selector=dict(text="Pressure (hPa)"), font=dict(color=INK, size=13), x=0, xanchor="left")
    fig.update_annotations(selector=dict(text="Change over the previous 3 hours (hPa)"), font=dict(color=INK, size=13), x=0, xanchor="left")
    return fig


def pressure_tendency(change_3h: float) -> str:
    if change_3h <= PRESSURE_FALLING_FAST:
        return "Falling fast: storm or heavy rain likely"
    if change_3h <= -1.0:
        return "Falling: weather getting worse"
    if change_3h >= 3.0:
        return "Rising fast: clearing, may turn windy"
    if change_3h >= 1.0:
        return "Rising: improving weather"
    return "Steady: little change expected"


# ------------------------------------------------------------------ VPD comfort
VPD_TEMPS = np.arange(16, 29)
VPD_RH = np.arange(20, 85, 5)


def vpd_band_index(value: float) -> int:
    for i, zone in enumerate(VPD_ZONES):
        if zone.low <= value < zone.high:
            return i
    return len(VPD_ZONES) - 1


def vpd_heatmap(frames: dict[str, pd.DataFrame], trail_minutes: int | None, height=560) -> go.Figure:
    grid = np.array([[vpd_kpa(t, rh) for t in VPD_TEMPS] for rh in VPD_RH])
    bands = np.vectorize(vpd_band_index)(grid)
    n = len(VPD_ZONES)
    scale = []
    for i, color in enumerate(VPD_COLORS):
        scale += [[i / n, color], [(i + 1) / n, color]]
    fig = go.Figure(
        go.Heatmap(
            x=VPD_TEMPS, y=VPD_RH, z=bands, zmin=0, zmax=n, colorscale=scale, showscale=False,
            text=np.round(grid, 1), texttemplate="%{text:.1f}", textfont=dict(size=10, color="#d9d9d9"),
            customdata=np.array([[VPD_ZONES[b].label for b in row] for row in bands]),
            hovertemplate="%{x} °C, %{y} % RH<br>VPD %{text:.2f} kPa · %{customdata}<extra></extra>",
            xgap=2, ygap=2,
        )
    )
    for room, frame in frames.items():
        if ROOMS[room].outdoor or not {"temperature", "humidity"} <= set(frame.columns):
            continue
        pair = frame[["temperature", "humidity"]].dropna()
        if pair.empty:
            continue
        color = ROOM_COLORS[room]
        if trail_minutes:
            recent = pair[pair.index > pair.index.max() - pd.Timedelta(minutes=trail_minutes)]
            fig.add_trace(go.Scatter(x=recent["temperature"].clip(15.5, 28.5), y=recent["humidity"].clip(17.5, 82.5),
                                     mode="lines", line=dict(color=color, width=2), opacity=0.7,
                                     hoverinfo="skip", showlegend=False))
        t, rh = pair.iloc[-1]
        fig.add_trace(go.Scatter(
            x=[min(max(t, 15.5), 28.5)], y=[min(max(rh, 17.5), 82.5)], mode="markers+text",
            marker=dict(size=16, color=color, line=dict(color="#ffffff", width=2)),
            text=[f" {ROOMS[room].label}"], textposition="middle right",
            textfont=dict(color=INK, size=12, family=FONT), name=ROOMS[room].label,
            hovertemplate=f"<b>{ROOMS[room].label}</b><br>{t:.1f} °C · {rh:.0f} % RH<br>VPD {vpd_kpa(t, rh):.2f} kPa<extra></extra>",
        ))
    fig.update_xaxes(title="Temperature (°C)", tickvals=VPD_TEMPS, ticktext=[f"{t}°" for t in VPD_TEMPS], showgrid=False)
    fig.update_yaxes(title="Humidity (%)", tickvals=VPD_RH[::2], ticktext=[f"{r}%" for r in VPD_RH[::2]], showgrid=False)
    base_layout(fig, height, "vpd-heatmap")
    fig.update_layout(showlegend=False, margin=dict(t=8))
    return fig


def vpd_series(frame: pd.DataFrame) -> pd.Series:
    pair = frame[["temperature", "humidity"]].dropna()
    return pd.Series([vpd_kpa(t, rh) for t, rh in pair.itertuples(index=False)], index=pair.index)


def vpd_timeline(frames: dict[str, pd.DataFrame], events: pd.DataFrame, height=560) -> go.Figure:
    fig = go.Figure()
    hi = 2.4
    for room, frame in frames.items():
        if ROOMS[room].outdoor or not {"temperature", "humidity"} <= set(frame.columns):
            continue
        series = vpd_series(frame)
        hi = max(hi, float(series.max()) + 0.1)
        fig.add_trace(go.Scatter(x=series.index, y=series.values, mode="lines", name=ROOMS[room].label,
                                 line=dict(color=ROOM_COLORS[room], width=2),
                                 hovertemplate=f"%{{y:.2f}} kPa<extra>{ROOMS[room].label}</extra>"))
    for zone, color in zip(VPD_ZONES, VPD_COLORS):
        z0, z1 = max(zone.low, 0), min(zone.high, hi)
        fig.add_hrect(y0=z0, y1=z1, fillcolor=_rgba(color, 0.35), line_width=0, layer="below")
        fig.add_annotation(x=0, xref="paper", y=z0, text=zone.label, showarrow=False, xanchor="left",
                           yanchor="bottom", font=dict(size=10, color=INK_2))
    _event_lines(fig, events, hi)
    fig.update_yaxes(range=[0, hi], title="VPD (kPa)")
    base_layout(fig, height, "vpd-timeline")
    fig.update_layout(hovermode="x unified")
    return fig
