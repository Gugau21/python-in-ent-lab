"""Graphic 02: Room floor plan view."""
from collections.abc import Sequence
from html import escape

import streamlit as st

from viz import LEVEL_COLORS, OK, RoomCard, Tile, room_plan

from .common import render_page_header, require_dataset, run_with_live_refresh

_FLOOR_SLOTS: dict[str, str] = {
    "office": "grid-column: 1; grid-row: 1;",
    "kitchen": "grid-column: 1; grid-row: 2;",
    "bedroom": "grid-column: 2; grid-row: 1 / 3;",
    "balcony": "grid-column: 3; grid-row: 1 / 3;",
}

_METRIC_SHORT_LABELS: dict[str, str] = {
    "temperature": "Temperature",
    "humidity": "Humidity",
    "co2": "CO₂",
    "smoke": "Smoke",
    "pressure": "Pressure",
    "pm25": "PM2.5",
}


def _room_badge_text(tile: Tile) -> str:
    if tile.status is None:
        return ""
    if tile.status.advice and len(tile.status.advice) <= 18:
        return tile.status.advice
    return tile.status.label


def floor_plan_html(cards: Sequence[RoomCard]) -> str:
    """Render Graphic 02: 4 rooms arranged on an architectural floor plan."""
    boxes = []
    for card in cards:
        slot = _FLOOR_SLOTS.get(card.room, "")

        rows = []
        for idx, tile in enumerate(card.tiles):
            label = escape(_METRIC_SHORT_LABELS.get(tile.metric, tile.metric_label))
            reading = escape(f"{tile.value_text} {tile.display_unit}")
            divider = "border-bottom: 1px solid var(--divider, rgba(128, 128, 128, 0.2));" if idx < len(card.tiles) - 1 else ""

            if tile.level == OK or tile.status is None:
                rows.append(
                    f"""
                    <div style="
                        display: flex;
                        align-items: center;
                        justify-content: space-between;
                        gap: 12px;
                        padding: 8px 0;
                        {divider}
                    ">
                        <span style="color: var(--text-muted, #64748b); font-size: 14px; font-weight: 500;">{label}</span>
                        <span style="color: var(--text-main, inherit); font-size: 15px; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap;">{reading}</span>
                    </div>
                    """
                )
            else:
                colors = LEVEL_COLORS[tile.level]
                tooltip = f' title="{escape(tile.status.advice)}"' if tile.status.advice else ""
                badge = escape(_room_badge_text(tile))
                rows.append(
                    f"""
                    <div style="
                        display: flex;
                        align-items: center;
                        justify-content: space-between;
                        gap: 12px;
                        padding: 8px 0;
                        {divider}
                    ">
                        <span style="color: var(--text-main, inherit); font-size: 14px; font-weight: 600;">{label}</span>
                        <div style="display: flex; align-items: center; gap: 10px;">
                            <span{tooltip} style="
                                display: inline-block;
                                background: {colors['background']};
                                color: {colors['text']};
                                font-size: 12px;
                                font-weight: 700;
                                padding: 3px 10px;
                                border-radius: 999px;
                                white-space: nowrap;
                            ">{badge}</span>
                            <span style="color: var(--text-main, inherit); font-size: 15px; font-weight: 800; font-variant-numeric: tabular-nums; white-space: nowrap;">{reading}</span>
                        </div>
                    </div>
                    """
                )

        boxes.append(
            f"""
            <div style="
                {slot}
                background: var(--surface-bg, rgba(128, 128, 128, 0.08));
                border: 1px solid var(--surface-border, rgba(128, 128, 128, 0.22));
                border-radius: 14px;
                padding: 16px 20px;
                display: flex;
                flex-direction: column;
                box-shadow: var(--tile-shadow, none);
                font-family: system-ui, -apple-system, sans-serif;
            ">
                <div style="color: var(--text-main, inherit); font-size: 19px; font-weight: 800; margin-bottom: 10px;">
                    {escape(card.label)}
                </div>
                <div>{"".join(rows)}</div>
            </div>
            """
        )

    return f"""
    <div style="
        display: grid;
        grid-template-columns: 1.05fr 1fr 1fr;
        grid-template-rows: 1fr 1fr;
        gap: 14px;
        min-height: 460px;
    ">
        {"".join(boxes)}
    </div>
    """


def render_floor_plan() -> None:
    def _body() -> None:
        ds = require_dataset()
        render_page_header("Room floor plan", ds)
        st.html(floor_plan_html(room_plan(ds)))

    run_with_live_refresh(_body)
