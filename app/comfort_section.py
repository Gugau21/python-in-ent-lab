"""The Comfort section shared by the Scenarios and Live pages."""
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from app.charts import Line, metric_chart
from app.comfort import VPD_BANDS, band_of, indoor_outdoor, paired, vpd_heatmap


@dataclass(frozen=True)
class ComfortSeries:
    """One room (or one variant of a room) to place on the comfort charts."""

    label: str
    pairs: pd.DataFrame  # from comfort.paired(), already filtered to one room
    colour: str


def series_for(frame: pd.DataFrame, rooms: dict[str, tuple[str, str]]) -> list[ComfortSeries]:
    """rooms maps room name -> (label, colour)."""
    pairs = paired(frame)
    return [ComfortSeries(label, pairs[pairs["room"] == room], colour)
            for room, (label, colour) in rooms.items() if (pairs["room"] == room).any()]


def render(series: list[ComfortSeries], temperature_frames: list[tuple[str, pd.DataFrame]],
           events: list[dict], zone, key: str, live: bool = False) -> None:
    """Comfort map with cards, VPD over time, and indoor vs outdoor temperature."""
    st.subheader("Comfort")
    if not series:
        st.info("No paired temperature and humidity readings yet.")
        return
    left, right = st.columns([3, 2])
    with left:
        st.plotly_chart(vpd_heatmap([(s.label, s.pairs, s.colour) for s in series]),
                        width="stretch", key=f"{key}-map")
    with right:
        for s in series:
            vpd = s.pairs["vpd"]
            if live:
                value, note = vpd.iloc[-1], f"now · range {vpd.min():.2f}–{vpd.max():.2f}"
            else:
                value, note = vpd.median(), f"median · range {vpd.min():.2f}–{vpd.max():.2f}"
            comfort = (s.pairs["band"] == "Comfort").mean() * 100
            with st.container(border=True):
                st.markdown(f"<span style='color:{s.colour}'>●</span> **{s.label}** · "
                            f"{band_of(value)}", unsafe_allow_html=True)
                st.metric("VPD", f"{value:.2f} kPa", f"{comfort:.0f} % of the time in comfort",
                          delta_color="off", label_visibility="collapsed")
                st.caption(f"{note} kPa")
        st.caption("Bands (kPa): " + " · ".join(
            f"{name} {low:g}–{high:g}" if high < 10 else f"{name} > {low:g}"
            for low, high, name, _ in VPD_BANDS)
            + ". Tetens: VPD = SVP(T) × (1 − RH/100); pressure does not affect it.")

    vpd_lines = [Line(s.label, s.pairs.rename(columns={"vpd": "value"})[["time", "value"]],
                      s.colour) for s in series]
    vpd_chart = metric_chart(vpd_lines, "vpd", events, zone)
    if len(temperature_frames) == 1:
        left, right = st.columns(2)
        left.plotly_chart(vpd_chart, width="stretch", key=f"{key}-vpd")
        right.plotly_chart(indoor_outdoor(temperature_frames[0][1]), width="stretch",
                           key=f"{key}-io")
        return
    # Comparisons: VPD of both variants together, then each variant against outdoors.
    st.plotly_chart(vpd_chart, width="stretch", key=f"{key}-vpd")
    for index, (column, (label, frame)) in enumerate(
            zip(st.columns(len(temperature_frames)), temperature_frames, strict=True)):
        chart = indoor_outdoor(frame)
        chart.update_layout(title={"text": f"Indoors vs outdoors: {label}"})
        column.plotly_chart(chart, width="stretch", key=f"{key}-io-{index}")
