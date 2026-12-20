"""Graphic 04: VPD comfort chart, zones legend and page."""
from html import escape

import altair as alt
import streamlit as st

from .common import (
    render_page_header,
    require_dataset,
    run_with_live_refresh,
    style_light_chart,
)
from viz import LEVEL_COLORS, VpdChart, vpd_chart

_VPD_POINT_COLORS: dict[str, str] = {
    "Too damp": "#2563eb",
    "Comfortable": "#2e8b57",
    "Too dry": "#c98a1a",
}


def vpd_altair_chart(vpd: VpdChart, *, height: int = 440) -> alt.Chart:
    """Build Graphic 04: VPD comfort bands, boundary curves, room points and hover crosshair."""
    t_min = float(vpd.bands["temperature"].min())
    t_max = float(vpd.bands["temperature"].max())
    h_min = 10.0
    max_pt_h = float(vpd.points["humidity"].max()) if not vpd.points.empty else 90.0
    h_max = max(90.0, min(100.0, (int(max_pt_h // 10) + 1) * 10.0))

    x_scale = alt.Scale(domain=[t_min, t_max], nice=False)
    y_scale = alt.Scale(domain=[h_min, h_max], nice=False)

    x_ticks = list(range(int(t_min), int(t_max) + 1))
    x_axis = alt.Axis(
        values=x_ticks,
        labelExpr="datum.value % 2 == 0 ? format(datum.value, '.0f') : ''",
        labelFlush=True,
    )
    y_axis = alt.Axis(format=".0f")

    bands_df = vpd.bands.copy()
    bands_df["y0"] = bands_df["y0"].clip(h_min, h_max)
    bands_df["y1"] = bands_df["y1"].clip(h_min, h_max)

    bands = (
        alt.Chart(bands_df)
        .mark_area(opacity=1.0, tooltip=None)
        .encode(
            x=alt.X("temperature:Q", scale=x_scale, axis=x_axis, title="Temperature (°C)"),
            y=alt.Y("y0:Q", scale=y_scale, axis=y_axis, title="Humidity (%)"),
            y2="y1:Q",
            color=alt.Color("color:N", scale=None),
            detail="zone:N",
        )
    )

    curves_df = vpd.curves.copy()
    curve_colors = alt.Scale(domain=["0.9 kPa", "1.8 kPa"], range=["#2563eb", "#c98a1a"])
    curves = (
        alt.Chart(curves_df)
        .mark_line(strokeWidth=2.2, clip=True, tooltip=None)
        .encode(
            x=alt.X("temperature:Q", scale=x_scale),
            y=alt.Y("humidity:Q", scale=y_scale),
            color=alt.Color("label:N", scale=curve_colors, legend=None),
        )
    )

    layers: list[alt.Chart] = [bands, curves]

    if not vpd.points.empty:
        pts = vpd.points.copy()
        pts["display_label"] = pts["label"] + " " + pts["vpd_text"]
        pts["color"] = pts["zone"].map(_VPD_POINT_COLORS).fillna("#0f1f2b")
        pts["x_base"] = t_min
        pts["y_base"] = h_min

        hover = alt.selection_point(
            fields=["label"],
            nearest=True,
            on="pointerover",
            empty=False,
            clear="pointerout",
        )

        layers.append(
            alt.Chart(pts)
            .mark_rule(color="#334155", strokeDash=[4, 4], strokeWidth=1.2, tooltip=None)
            .encode(
                x=alt.X("temperature:Q", scale=x_scale),
                y=alt.Y("y_base:Q", scale=y_scale),
                y2="humidity:Q",
                opacity=alt.when(hover).then(alt.value(0.75)).otherwise(alt.value(0)),
            )
        )
        layers.append(
            alt.Chart(pts)
            .mark_rule(color="#334155", strokeDash=[4, 4], strokeWidth=1.2, tooltip=None)
            .encode(
                x=alt.X("x_base:Q", scale=x_scale),
                x2="temperature:Q",
                y=alt.Y("humidity:Q", scale=y_scale),
                opacity=alt.when(hover).then(alt.value(0.75)).otherwise(alt.value(0)),
            )
        )
        layers.append(
            alt.Chart(pts)
            .mark_circle(size=130, stroke="#ffffff", strokeWidth=2.4)
            .encode(
                x=alt.X("temperature:Q", scale=x_scale),
                y=alt.Y("humidity:Q", scale=y_scale),
                color=alt.Color("color:N", scale=None),
                tooltip=[
                    alt.Tooltip("label:N", title="Room"),
                    alt.Tooltip("temperature:Q", title="Temperature (°C)", format=".1f"),
                    alt.Tooltip("humidity:Q", title="Humidity (%)", format=".0f"),
                    alt.Tooltip("vpd:Q", title="VPD (kPa)", format=".2f"),
                    alt.Tooltip("zone:N", title="Comfort"),
                ],
            )
            .add_params(hover)
        )
        layers.append(
            alt.Chart(pts)
            .mark_text(
                align="left",
                dx=10,
                dy=2,
                fontSize=12,
                fontWeight="bold",
                color="#0f1f2b",
                tooltip=None,
            )
            .encode(
                x=alt.X("temperature:Q", scale=x_scale),
                y=alt.Y("humidity:Q", scale=y_scale),
                text="display_label:N",
            )
        )

    chart = alt.layer(*layers).properties(height=height)
    return style_light_chart(chart, right_pad=14)


def vpd_zones_legend_html(vpd: VpdChart, *, active_zone: str = "") -> str:
    """Render the VPD zone legend card under the NOW panel, top-to-bottom matching the chart."""
    rows = []
    for zone in vpd.zones:
        if zone.low == 0:
            band_range = f"< {zone.high:g} kPa"
        elif zone.high == float("inf"):
            band_range = f"≥ {zone.low:g} kPa"
        else:
            band_range = f"{zone.low:g}-{zone.high:g} kPa"
        is_active = zone.label == active_zone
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
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="
                        width: 13px;
                        height: 13px;
                        border-radius: 3px;
                        background: {escape(zone.color)};
                        flex-shrink: 0;
                    "></span>
                    <span style="font-weight: {weight}; opacity: {text_opacity};">{escape(zone.label)}</span>
                </div>
                <span style="opacity: 0.7; font-variant-numeric: tabular-nums; white-space: nowrap;">
                    {escape(band_range)}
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


def _vpd_headline_html(
    *,
    caption: str,
    value_text: str,
    badge: str,
    level: str,
    badge_bg: str | None = None,
    badge_fg: str | None = None,
    todo: str = "",
) -> str:
    colors = LEVEL_COLORS[level]
    bg = badge_bg or colors["background"]
    fg = badge_fg or colors["text"]
    todo_html = (
        f"""
        <div style="margin-bottom: 12px;">
            <div style="font-size: 11px; font-weight: 700; letter-spacing: 0.05em; color: #0f766e; text-transform: uppercase; margin-bottom: 4px;">
                What to do
            </div>
            <div style="font-size: 13px; font-weight: 700; line-height: 1.45;">{escape(todo)}</div>
        </div>
        """
        if todo
        else ""
    )
    return f"""
    <div style="font-family: system-ui, -apple-system, sans-serif; padding-bottom: 4px;">
        <div style="font-size: 11px; font-weight: 700; letter-spacing: 0.04em; opacity: 0.7; text-transform: uppercase;">
            {escape(caption)}
        </div>
        <div style="margin: 5px 0 8px; display: flex; align-items: baseline; gap: 5px;">
            <span style="font-size: 34px; font-weight: 800; line-height: 1;">{escape(value_text)}</span>
            <span style="font-size: 14px; font-weight: 600; opacity: 0.75;">kPa</span>
        </div>
        <span style="
            display: inline-block;
            background: {bg};
            color: {fg};
            font-size: 12px;
            font-weight: 700;
            padding: 4px 12px;
            border-radius: 999px;
            margin-bottom: 12px;
        ">{escape(badge)}</span>
        {todo_html}
    </div>
    """


def _select_vpd_room(room: str) -> None:
    st.session_state["vpd_room"] = room


def render_vpd_comfort() -> None:
    def _body() -> None:
        ds = require_dataset()
        vpd = vpd_chart(ds)
        render_page_header("VPD comfort", ds)

        now_pts = vpd.points[vpd.points["moment"] == "now"]
        rooms = list(now_pts["room"])
        selected_room = st.session_state.get("vpd_room")
        if selected_room not in rooms:
            selected_room = vpd.focus if vpd.focus in rooms else (rooms[0] if rooms else None)

        chart_col, info_col = st.columns([3.5, 1.0], gap="large")
        with chart_col:
            st.altair_chart(vpd_altair_chart(vpd), width="stretch", theme=None)

        with info_col:
            if selected_room is not None:
                focus_row = now_pts[now_pts["room"] == selected_room].iloc[0]
                zone_by_label = {z.label: z for z in vpd.zones}
                active_zone_name = str(focus_row["zone"])
                active_zone = zone_by_label.get(active_zone_name)
                badge_bg = active_zone.color if active_zone else None
                badge_fg = "#1e40af" if badge_bg == "#d4e5f2" else None

                with st.container(key="vpd_now_card"):
                    st.html(
                        _vpd_headline_html(
                            caption=f"{focus_row['label']} now",
                            value_text=str(focus_row["vpd_text"]),
                            badge=active_zone_name,
                            level=str(focus_row["level"]),
                            badge_bg=badge_bg,
                            badge_fg=badge_fg,
                            todo=active_zone.advice if active_zone else "",
                        )
                    )
                    for row in now_pts.itertuples():
                        is_selected = row.room == selected_room
                        label = f"{row.label} **{row.vpd_text} kPa ({row.temperature:.1f} °C, {row.humidity:.0f} %)**"
                        st.button(
                            label,
                            key=f"vpd_pick_{row.room}",
                            type="primary" if is_selected else "secondary",
                            width="stretch",
                            on_click=_select_vpd_room,
                            args=(row.room,),
                        )

                st.html(vpd_zones_legend_html(vpd, active_zone=active_zone_name))

    run_with_live_refresh(_body)
