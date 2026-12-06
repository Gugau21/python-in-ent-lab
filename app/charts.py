"""Shared Plotly charts: one metric per chart, comfort zones, labelled events."""
from dataclasses import dataclass
from datetime import datetime, tzinfo

import pandas as pd
import plotly.graph_objects as go

from app.data import DISPLAY_UNITS, METRIC_NAMES

# Validated reference palette, categorical slots 1-3, plus a neutral for "outside".
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
OUTDOOR_GREY = "#8c8c8c"
ROOM_COLOURS = {"office": BLUE, "bedroom": ORANGE, "kitchen": AQUA, "balcony": OUTDOOR_GREY}

# Status bands always carry a text label, never colour alone.
GOOD, WARN, BAD = "rgba(0,138,23,0.10)", "rgba(242,166,0,0.12)", "rgba(236,70,71,0.12)"
ZONES: dict[str, list[tuple[float, float, str, str]]] = {
    "co2": [(0, 800, "Fresh", GOOD), (800, 1400, "Stuffy", WARN),
            (1400, 100_000, "Bad: headache, poor sleep", BAD)],
    "smoke": [(4, 1_000, "Smoke alarm level", BAD)],
    "pm25": [(15, 10_000, "Above WHO daily guideline", BAD)],
    "temperature": [(-50, 18, "Too cold indoors", WARN), (26, 100, "Too hot", BAD)],
    # Same bands as the comfort map (app/comfort.py).
    "vpd": [(0, 0.6, "Damp", "rgba(37,125,224,0.14)"),
            (0.6, 0.8, "Slightly humid", "rgba(0,184,148,0.12)"),
            (0.8, 1.6, "Comfort", GOOD), (1.6, 2.0, "Slightly dry", WARN),
            (2.0, 10, "Too dry", BAD)],
}


NON_NEGATIVE = {"co2", "smoke", "pm25", "humidity", "vpd"}


MAX_POINTS = 720  # per line; a day at one point per 2 minutes still looks continuous


def thin(frame: pd.DataFrame, limit: int = MAX_POINTS) -> pd.DataFrame:
    """Every n-th row, so long series stay light in the browser (display only)."""
    step = max(1, -(-len(frame) // limit))
    return frame.iloc[::step]


@dataclass(frozen=True)
class Line:
    label: str
    frame: pd.DataFrame  # columns time, value (one series)
    colour: str
    dash: str = "solid"


def style(fig: go.Figure, unit: str, height: int = 320) -> go.Figure:
    """Recessive axes, one y-axis, crosshair hover, legend on top."""
    fig.update_layout(height=height, margin={"l": 10, "r": 10, "t": 40, "b": 10},
                      hovermode="x unified", legend={"orientation": "h", "y": 1.15, "x": 0},
                      yaxis_title=unit, xaxis_title=None)
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zeroline=False)
    return fig


def metric_chart(lines: list[Line], metric: str, events: list[dict],
                 zone: tzinfo | None = None, height: int = 320) -> go.Figure:
    """Lines for one metric, its comfort bands and dashed event markers."""
    unit = DISPLAY_UNITS.get(metric, "")
    fig = go.Figure()
    values = []
    for line in lines:
        if line.frame.empty:
            continue
        values.extend(line.frame["value"].tolist())
        shown = thin(line.frame)
        fig.add_trace(go.Scatter(
            x=shown["time"], y=shown["value"], name=line.label, mode="lines",
            line={"color": line.colour, "width": 2, "dash": line.dash},
            hovertemplate=f"%{{y:.1f}} {unit}<extra>{line.label}</extra>"))
    if not values:
        return style(fig, unit, height)

    # Fix the y-range from the data so that wide zone bands cannot stretch it.
    low, high = min(values), max(values)
    pad = max((high - low) * 0.08, 0.5)
    low, high = low - pad, high + pad
    if metric in NON_NEGATIVE:
        low = max(low, 0.0)
    fig.update_yaxes(range=[low, high])
    for start, end, label, colour in ZONES.get(metric, []):
        if end <= low or start >= high:
            continue
        fig.add_hrect(y0=max(start, low), y1=min(end, high), fillcolor=colour, line_width=0,
                      layer="below", annotation_text=label, annotation_position="bottom left",
                      annotation_font={"size": 11, "color": "#8c8c8c"})

    for event in events:
        moment = datetime.fromisoformat(event["time"])
        if zone is not None:
            moment = moment.astimezone(zone)
        fig.add_vline(x=moment, line_dash="dash", line_width=1, line_color="#8c8c8c")
        fig.add_annotation(x=moment, y=1, yref="paper", text=event["label"], showarrow=False,
                           textangle=-90, xanchor="right", yanchor="top",
                           font={"size": 10, "color": "#9c9c9c"})
    fig.update_layout(title={"text": f"{METRIC_NAMES.get(metric, metric)} ({unit})",
                             "font": {"size": 15}, "x": 0, "y": 0.98})
    return style(fig, unit, height)
