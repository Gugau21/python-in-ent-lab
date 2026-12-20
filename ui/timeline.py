"""Graphic 03: Metric over time chart, zones legend and page."""
from collections.abc import Sequence
from datetime import timedelta
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from viz import ATTENTION, COMFORT_BOX, LEVEL_COLORS, OK, Timeline, metric_timeline

from .common import (
    is_dark_theme,
    render_page_header,
    require_dataset,
    run_with_live_refresh,
    style_light_chart,
    summary_panel_html,
)

TIME_WINDOWS: dict[str, timedelta | None] = {
    "1 hour": timedelta(hours=1),
    "6 hours": timedelta(hours=6),
    "24 hours": timedelta(hours=24),
    "7 days": timedelta(days=7),
    "All data": None,
}

_TOOLTIP_FORMATS: dict[str, str] = {
    "temperature": ".1f",
    "humidity": ".0f",
    "co2": ".0f",
    "smoke": ".1f",
    "pressure": ".0f",
    "pm25": ".0f",
}


def _strip_tz(series: pd.Series) -> pd.Series:
    return series.dt.tz_localize(None) if series.dt.tz is not None else series


def _timeline_x_axis(span: timedelta) -> alt.Axis:
    if span <= timedelta(hours=2):
        return alt.Axis(
            tickCount=12,
            labelExpr="minutes(datum.value) % 10 == 0 ? timeFormat(datum.value, '%H:%M') : ''",
            labelFlush=True,
        )
    if span <= timedelta(hours=8):
        return alt.Axis(
            tickCount=24,
            labelExpr="minutes(datum.value) % 30 == 0 ? timeFormat(datum.value, '%H:%M') : ''",
            labelFlush=True,
        )
    if span <= timedelta(hours=36):
        return alt.Axis(format="%H:%M", tickCount=12, labelFlush=True)
    return alt.Axis(format="%b %d", tickCount=8, labelFlush=True)


def indoor_humidity_zones(series: pd.DataFrame) -> pd.DataFrame:
    """Comfort bands for indoor relative humidity (%) from slide 12's 40-60 % comfort box."""
    low_rh = COMFORT_BOX.humidity_low
    high_rh = COMFORT_BOX.humidity_high
    data_min = float(series["value"].min()) if not series.empty else low_rh
    data_max = float(series["value"].max()) if not series.empty else high_rh
    y_min = max(0.0, min(low_rh - 15.0, data_min - 5.0))
    y_max = min(100.0, max(high_rh + 10.0, data_max + 5.0))
    return pd.DataFrame(
        [
            {"label": "Too dry", "y0": y_min, "y1": low_rh, "level": ATTENTION, "color": "#f7d8ad", "advice": "Humidifier or less heating"},
            {"label": "Comfortable", "y0": low_rh, "y1": high_rh, "level": OK, "color": "#cdeadb", "advice": ""},
            {"label": "Too damp", "y0": high_rh, "y1": y_max, "level": ATTENTION, "color": "#d4e5f2", "advice": "Air the room; cooker hood on when cooking"},
        ]
    )


def _apply_zones_to_series(series: pd.DataFrame, zones_df: pd.DataFrame) -> pd.DataFrame:
    out = series.copy()
    out["zone"] = ""
    for row in zones_df.itertuples():
        mask = (out["value"] >= row.y0) & (out["value"] <= row.y1)
        out.loc[mask, "zone"] = row.label
    return out


def timeline_altair_chart(
    tl: Timeline,
    *,
    zones_override: pd.DataFrame | None = None,
    thresholds: Sequence[tuple[float, str]] = (),
    height: int = 420,
) -> alt.Chart:
    """Build Graphic 03: metric over time with coloured zone bands and hover crosshair."""
    series = tl.series.copy()
    series["time"] = _strip_tz(series["time"])
    zones_df = tl.zones if zones_override is None else zones_override
    if zones_override is not None and not zones_override.empty:
        series = _apply_zones_to_series(series, zones_override)

    y_title = f"{tl.metric_label} ({tl.display_unit})"
    val_fmt = _TOOLTIP_FORMATS.get(tl.metric, ".1f")
    has_zones = not zones_df.empty
    if has_zones:
        y_min = float(zones_df["y0"].min())
        y_max = float(zones_df["y1"].max())
        y_scale = alt.Scale(domain=[y_min, y_max], nice=False)
    else:
        y_scale = alt.Scale(zero=False)

    span = (series["time"].max() - series["time"].min()) if len(series) > 1 else timedelta(hours=1)
    x_scale = alt.Scale(nice=False)
    x_enc = alt.X("time:T", title=None, scale=x_scale, axis=_timeline_x_axis(span))

    layers: list[alt.Chart] = []

    if has_zones and not series.empty:
        banded = zones_df.assign(x0=series["time"].min(), x1=series["time"].max())
        layers.append(
            alt.Chart(banded)
            .mark_rect(opacity=1.0, tooltip=None)
            .encode(
                x=alt.X("x0:T", scale=x_scale),
                x2="x1:T",
                y=alt.Y("y0:Q", scale=y_scale, title=y_title),
                y2="y1:Q",
                color=alt.Color("color:N", scale=None),
            )
        )

    if thresholds:
        thresh_df = pd.DataFrame([{"y": val, "label": lbl} for val, lbl in thresholds])
        layers.append(
            alt.Chart(thresh_df)
            .mark_rule(color="#b91c1c", strokeDash=[6, 4], strokeWidth=2, tooltip=None)
            .encode(y=alt.Y("y:Q", scale=y_scale))
        )
        if not series.empty:
            thresh_lbl = thresh_df.assign(x_end=series["time"].max())
            layers.append(
                alt.Chart(thresh_lbl)
                .mark_text(
                    align="right",
                    dx=-6,
                    dy=14,
                    fontSize=12,
                    fontWeight="bold",
                    color="#991b1b",
                    tooltip=None,
                )
                .encode(
                    x="x_end:T",
                    y=alt.Y("y:Q", scale=y_scale),
                    text="label:N",
                )
            )

    dark_canvas = is_dark_theme() and not has_zones
    line_color = "#f1f5f9" if dark_canvas else "#0f1f2b"
    rule_color = "#cbd5e1" if dark_canvas else "#334155"
    dot_stroke = "#1e293b" if dark_canvas else "#ffffff"

    layers.append(
        alt.Chart(series)
        .mark_line(color=line_color, strokeWidth=2.5, tooltip=None)
        .encode(
            x=x_enc,
            y=alt.Y("value:Q", scale=y_scale, title=y_title),
        )
    )

    if not series.empty:
        hover = alt.selection_point(
            fields=["time"],
            nearest=True,
            on="pointerover",
            empty=False,
            clear="pointerout",
        )
        tooltip_fields = [
            alt.Tooltip("time:T", title="Time", format="%b %d, %H:%M"),
            alt.Tooltip("value:Q", title=y_title, format=val_fmt),
        ]
        if has_zones:
            tooltip_fields.append(alt.Tooltip("zone:N", title="Zone"))

        layers.append(
            alt.Chart(series)
            .mark_rule(color=rule_color, strokeDash=[4, 4], strokeWidth=1.3)
            .encode(
                x="time:T",
                opacity=alt.when(hover).then(alt.value(0.75)).otherwise(alt.value(0)),
                tooltip=tooltip_fields,
            )
            .add_params(hover)
        )
        layers.append(
            alt.Chart(series)
            .mark_circle(size=95, color=line_color, stroke=dot_stroke, strokeWidth=2.2, tooltip=None)
            .encode(
                x="time:T",
                y=alt.Y("value:Q", scale=y_scale),
                opacity=alt.when(hover).then(alt.value(1)).otherwise(alt.value(0)),
            )
        )

    if tl.now is not None:
        now_color = LEVEL_COLORS[tl.now.level]["accent"]
        if zones_override is not None and not zones_override.empty:
            matched = zones_override[(zones_override["y0"] <= tl.now.value) & (tl.now.value <= zones_override["y1"])]
            if not matched.empty:
                now_color = LEVEL_COLORS[str(matched.iloc[0]["level"])]["accent"]
        now_df = pd.DataFrame(
            [
                {
                    "time": tl.now.time.tz_localize(None) if tl.now.time.tzinfo else tl.now.time,
                    "value": tl.now.value,
                    "color": now_color,
                }
            ]
        )
        layers.append(
            alt.Chart(now_df)
            .mark_circle(size=105, stroke=dot_stroke, strokeWidth=2.4, tooltip=None)
            .encode(
                x="time:T",
                y=alt.Y("value:Q", scale=y_scale),
                color=alt.Color("color:N", scale=None),
            )
        )

    chart = alt.layer(*layers).properties(height=height)
    return style_light_chart(chart, right_pad=12, has_bands=has_zones)


def _fmt_bound(value: float) -> str:
    if value == int(value):
        return f"{int(value):,}".replace(",", " ")
    return f"{value:g}"


def zones_legend_html(zones_df: pd.DataFrame, unit: str, *, active_zone: str = "") -> str:
    """Render a compact zone-band legend card placed directly under the NOW card."""
    if zones_df.empty:
        return ""

    total = len(zones_df)
    rows = []
    for idx in range(total - 1, -1, -1):
        row = zones_df.iloc[idx]
        y0, y1 = float(row["y0"]), float(row["y1"])
        if idx == total - 1:
            band_range = f"≥ {_fmt_bound(y0)}"
        elif idx == 0:
            band_range = f"0-{_fmt_bound(y1)}" if y0 == 0 else f"< {_fmt_bound(y1)}"
        else:
            band_range = f"{_fmt_bound(y0)}-{_fmt_bound(y1)}"

        is_active = str(row["label"]) == active_zone
        weight = "700" if is_active else "500"
        text_opacity = "1" if is_active else "0.78"
        rows.append(
            f"""
            <div style="
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 8px;
                padding: 4px 0;
                font-size: 12px;
            ">
                <div style="display: flex; align-items: center; gap: 8px; min-width: 0;">
                    <span style="
                        width: 13px;
                        height: 13px;
                        border-radius: 3px;
                        background: {escape(str(row['color']))};
                        flex-shrink: 0;
                    "></span>
                    <span style="font-weight: {weight}; opacity: {text_opacity};">{escape(str(row['label']))}</span>
                </div>
                <span style="opacity: 0.7; font-variant-numeric: tabular-nums; white-space: nowrap;">
                    {escape(band_range)} {escape(unit)}
                </span>
            </div>
            """
        )

    return f"""
    <div style="
        margin-top: 12px;
        background: var(--surface-bg, rgba(128, 128, 128, 0.08));
        border: 1px solid var(--surface-border, rgba(128, 128, 128, 0.22));
        border-radius: 14px;
        padding: 12px 16px;
        font-family: system-ui, -apple-system, sans-serif;
    ">
        <div style="font-size: 11px; font-weight: 700; letter-spacing: 0.04em; opacity: 0.7; text-transform: uppercase; margin-bottom: 6px;">
            Zones
        </div>
        {"".join(rows)}
    </div>
    """


def render_metric_over_time() -> None:
    def _body() -> None:
        ds = require_dataset()
        render_page_header("Metric over time", ds)

        rooms = list(dict.fromkeys(room for room, _ in ds.streams))
        default_room = st.session_state.get("selected_room")
        room_idx = rooms.index(default_room) if default_room in rooms else 0

        c1, c2, c3 = st.columns([1.2, 1.2, 1.2], gap="medium")
        with c1:
            room = st.selectbox(
                "Room",
                options=rooms,
                index=room_idx,
                format_func=lambda key: ds.room(key)["label"],
                filter_mode=None,
                key="timeline_room",
            )
        room_metrics = [m for r, m in ds.streams if r == room]
        with c2:
            metric = st.selectbox(
                "Metric",
                options=room_metrics,
                format_func=lambda key: ds.metric(key)["label"],
                filter_mode=None,
                key="timeline_metric",
            )
        with c3:
            window_label = st.selectbox(
                "Window",
                options=list(TIME_WINDOWS),
                index=2,
                filter_mode=None,
                key="timeline_window",
            )

        tl = metric_timeline(ds, room, metric, last=TIME_WINDOWS[window_label])
        thresholds = ((8.0, "Alarm level 8.0"),) if metric == "smoke" else ()
        zones_override = (
            indoor_humidity_zones(tl.series)
            if metric == "humidity" and not ds.room(room).get("outdoor")
            else None
        )
        active_zones = tl.zones if zones_override is None else zones_override

        chart_col, info_col = st.columns([3.5, 1.0], gap="large")
        with chart_col:
            st.altair_chart(
                timeline_altair_chart(tl, zones_override=zones_override, thresholds=thresholds),
                width="stretch",
                theme=None,
            )
        with info_col:
            if tl.now is not None:
                stats = []
                if tl.peak is not None:
                    stats.append(("Peak", f"{tl.peak.value_text} {tl.display_unit} ({tl.peak.time.strftime('%H:%M')})"))
                if tl.low is not None:
                    stats.append(("Low", f"{tl.low.value_text} {tl.display_unit} ({tl.low.time.strftime('%H:%M')})"))
                if tl.resampled:
                    stats.append(("Averaged", tl.resampled))

                badge = tl.now.zone or ""
                level = tl.now.level
                advice = ""
                badge_bg = None
                badge_fg = None
                if not active_zones.empty:
                    matched = (
                        active_zones[(active_zones["y0"] <= tl.now.value) & (tl.now.value <= active_zones["y1"])]
                        if zones_override is not None
                        else (active_zones[active_zones["label"] == badge] if badge else pd.DataFrame())
                    )
                    if not matched.empty:
                        row = matched.iloc[0]
                        badge = str(row["label"])
                        level = str(row["level"])
                        advice = str(row["advice"])
                        badge_bg = str(row["color"])
                        if badge_bg == "#d4e5f2":
                            badge_fg = "#1e40af"

                st.html(
                    summary_panel_html(
                        caption=f"Now, {tl.now.time.strftime('%H:%M')}",
                        value_text=tl.now.value_text,
                        unit=tl.display_unit,
                        badge=badge,
                        level=level,
                        badge_bg=badge_bg,
                        badge_fg=badge_fg,
                        todo=advice,
                        stats=stats,
                    )
                    + zones_legend_html(active_zones, tl.display_unit, active_zone=badge)
                )

    run_with_live_refresh(_body)
