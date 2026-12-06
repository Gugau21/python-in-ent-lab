"""Comfort views: vapour-pressure deficit (VPD) and indoor vs outdoor temperature.

VPD combines temperature and relative humidity into one number for how dry the
air feels: Tetens formula, VPD = SVP(T) * (1 - RH / 100). Pressure does not
affect it.
"""
from math import exp

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from app.charts import BLUE, ORANGE, OUTDOOR_GREY, style

# (low, high, name, colour) in kPa; colours are the reference palette, translucent.
VPD_BANDS = [
    (0.0, 0.6, "Damp / mould risk", "rgba(37,125,224,0.40)"),
    (0.6, 0.8, "Slightly humid", "rgba(0,184,148,0.30)"),
    (0.8, 1.6, "Comfort", "rgba(0,138,23,0.40)"),
    (1.6, 2.0, "Slightly dry", "rgba(242,166,0,0.40)"),
    (2.0, 10.0, "Too dry", "rgba(236,70,71,0.40)"),
]


def vpd_kpa(temperature: float, humidity: float) -> float:
    """Vapour-pressure deficit in kPa from °C and % relative humidity."""
    saturation = 0.6108 * exp(17.27 * temperature / (temperature + 237.3))
    return saturation * (1.0 - humidity / 100.0)


def band_of(vpd: float) -> str:
    for low, high, name, _ in VPD_BANDS:
        if low <= vpd < high:
            return name
    return VPD_BANDS[-1][2]


def paired(frame: pd.DataFrame) -> pd.DataFrame:
    """Indoor temperature and humidity at the same moment, with VPD and its band."""
    indoor = frame[(frame["room"] != "balcony")
                   & frame["metric"].isin(["temperature", "humidity"])]
    if indoor.empty:
        return pd.DataFrame(columns=["time", "room", "temperature", "humidity", "vpd", "band"])
    wide = indoor.pivot_table(index=["time", "room"], columns="metric", values="value")
    wide = wide.dropna().reset_index()
    wide["vpd"] = [vpd_kpa(t, h) for t, h in zip(wide["temperature"], wide["humidity"],
                                                 strict=True)]
    wide["band"] = wide["vpd"].map(band_of)
    return wide


def vpd_heatmap(points: list[tuple[str, pd.DataFrame, str]], every: int = 5,
                height: int = 520) -> go.Figure:
    """The comfort grid, with each room's readings as dots (every `every` minutes).

    Dots rather than lines: zoom in to see where a room was, hover for the time.
    """
    temps = np.arange(14, 31, 1.0)
    hums = np.arange(20, 91, 5.0)
    z = [[vpd_kpa(t, h) for t in temps] for h in hums]
    index = [[next(i for i, b in enumerate(VPD_BANDS) if b[0] <= v < b[1]) for v in row]
             for row in z]
    scale = []
    for i, band in enumerate(VPD_BANDS):
        scale += [[i / len(VPD_BANDS), band[3]], [(i + 1) / len(VPD_BANDS), band[3]]]
    fig = go.Figure(go.Heatmap(
        x=temps, y=hums, z=index, zmin=-0.5, zmax=len(VPD_BANDS) - 0.5, colorscale=scale,
        showscale=False, xgap=2, ygap=2, text=[[f"{v:.1f}" for v in row] for row in z],
        texttemplate="%{text}", textfont={"size": 9, "color": "rgba(255,255,255,0.55)"},
        customdata=[[VPD_BANDS[i][2] for i in row] for row in index],
        hovertemplate="%{x:.0f} °C · %{y:.0f} % RH<br>VPD %{text} kPa · %{customdata}"
                      "<extra></extra>"))
    for label, frame, colour in points:
        sample = frame.iloc[::every]
        fig.add_trace(go.Scatter(
            x=sample["temperature"], y=sample["humidity"], mode="markers", name=label,
            marker={"size": 8, "color": colour, "line": {"width": 1.5, "color": "#191919"}},
            customdata=np.stack([sample["time"].dt.strftime("%d %b %H:%M"), sample["vpd"],
                                 sample["band"]], axis=-1),
            hovertemplate=(f"<b>{label}</b> %{{customdata[0]}}<br>%{{x:.1f}} °C · "
                           "%{y:.1f} % RH<br>VPD %{customdata[1]:.2f} kPa · "
                           "%{customdata[2]}<extra></extra>")))
    fig.update_layout(title={"text": "Comfort map: VPD by temperature and humidity",
                             "font": {"size": 15}, "x": 0, "y": 0.98},
                      xaxis_title="Temperature (°C)", hovermode="closest")
    fig = style(fig, "Humidity (%)", height)
    fig.update_layout(hovermode="closest", xaxis_title="Temperature (°C)")
    fig.update_xaxes(range=[13.5, 30.5], showgrid=False)
    fig.update_yaxes(range=[17.5, 92.5], showgrid=False)
    return fig


def indoor_outdoor(frame: pd.DataFrame, events: list[dict] | None = None,
                   height: int = 360) -> go.Figure:
    """Indoor average with the coldest-to-warmest room band, against outdoor."""
    temps = frame[frame["metric"] == "temperature"]
    table = temps.pivot_table(index="time", columns="room", values="value")
    indoor = table.drop(columns=["balcony"], errors="ignore")
    fig = go.Figure()
    if not indoor.empty:
        low, high, mean = indoor.min(axis=1), indoor.max(axis=1), indoor.mean(axis=1)
        fig.add_trace(go.Scatter(x=indoor.index, y=high, mode="lines", line={"width": 0},
                                 showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=indoor.index, y=low, mode="lines", line={"width": 0},
                                 fill="tonexty", fillcolor="rgba(37,125,224,0.22)",
                                 name="Coldest to warmest room", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=indoor.index, y=mean, mode="lines", name="Indoor average",
                                 line={"color": BLUE, "width": 2},
                                 hovertemplate="%{y:.1f} °C<extra>Indoor average</extra>"))
    if "balcony" in table:
        fig.add_trace(go.Scatter(x=table.index, y=table["balcony"], mode="lines",
                                 name="Outdoor", line={"color": ORANGE, "width": 2},
                                 hovertemplate="%{y:.1f} °C<extra>Outdoor</extra>"))
        if table["balcony"].min() < 3:
            fig.add_hline(y=0, line_dash="dash", line_color=OUTDOOR_GREY, line_width=1,
                          annotation_text="0 °C, freezing", annotation_position="top left",
                          annotation_font={"size": 11, "color": OUTDOOR_GREY})
    for event in events or []:
        moment = pd.Timestamp(event["time"]).tz_convert(table.index.tz) if len(table) else None
        if moment is not None:
            fig.add_vline(x=moment, line_dash="dot", line_width=1, line_color=OUTDOOR_GREY)
    fig.update_layout(title={"text": "Temperature: indoors vs outdoors", "font": {"size": 15},
                             "x": 0, "y": 0.98})
    return style(fig, "°C", height)
