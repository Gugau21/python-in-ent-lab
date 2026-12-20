"""Graphic 01: Live sensor tiles grouped into a compact 2x2 board."""
from collections import defaultdict
from collections.abc import Sequence
from html import escape

import streamlit as st

from viz import LEVEL_COLORS, Tile, live_tiles

from .common import render_page_header, require_dataset, run_with_live_refresh

_METRIC_GROUPS: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("Temperature", ("temperature",), False),
    ("Humidity", ("humidity",), False),
    ("CO₂", ("co2",), False),
    ("Smoke, Pressure & PM2.5", ("smoke", "pressure", "pm25"), True),
)


def _badge_text(tile: Tile) -> str:
    if tile.status is None:
        return ""
    label, advice = tile.status.label, tile.status.advice
    if advice and len(label) + len(advice) <= 22:
        return f"{label} · {advice.lower()}"
    return label


def tile_html(tile: Tile, *, show_metric: bool = True) -> str:
    colors = LEVEL_COLORS[tile.level]
    accent = "#94a3b8" if tile.status is None else colors["accent"]
    header = (
        f"{escape(tile.metric_label)} · {escape(tile.room_label)}"
        if show_metric
        else escape(tile.room_label)
    )
    badge = ""
    if tile.status is not None:
        tooltip = f' title="{escape(tile.status.advice)}"' if tile.status.advice else ""
        badge = f"""
            <span{tooltip} style="
                display: inline-block;
                background: {colors['background']};
                color: {colors['text']};
                font-size: 11px;
                font-weight: 700;
                padding: 3px 9px;
                border-radius: 999px;
                white-space: nowrap;
            ">
                {escape(_badge_text(tile))}
            </span>
        """
    return f"""
    <div style="
        background: var(--tile-bg, rgba(128, 128, 128, 0.09));
        border: 1px solid var(--tile-border, rgba(128, 128, 128, 0.2));
        border-radius: 10px;
        border-left: 4px solid {accent};
        box-shadow: var(--tile-shadow, none);
        padding: 10px 14px;
        font-family: system-ui, -apple-system, sans-serif;
    ">
        <div style="color: var(--text-muted, #5b6770); font-size: 12px; font-weight: 600; margin-bottom: 4px;">
            {header}
        </div>
        <div style="display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 8px;">
            <div style="display: flex; align-items: baseline; gap: 5px;">
                <span style="color: var(--text-main, inherit); font-size: 28px; font-weight: 800; line-height: 1.05;">
                    {escape(tile.value_text)}
                </span>
                <span style="color: var(--text-muted, #5b6770); font-size: 14px; font-weight: 600;">
                    {escape(tile.display_unit)}
                </span>
            </div>
            {badge}
        </div>
    </div>
    """


def tiles_board_html(tiles: Sequence[Tile]) -> str:
    """Render tiles in a 2x2 grid of metric areas so all 14 fit on one screen."""
    by_metric: dict[str, list[Tile]] = defaultdict(list)
    for tile in tiles:
        by_metric[tile.metric].append(tile)

    areas = []
    for title, metrics, show_metric in _METRIC_GROUPS:
        grouped = [tile for m in metrics for tile in by_metric.get(m, ())]
        if not grouped:
            continue
        cards = "".join(tile_html(tile, show_metric=show_metric) for tile in grouped)
        areas.append(f"""
        <section style="
            background: var(--area-bg, rgba(128, 128, 128, 0.08));
            border: 1px solid var(--surface-border, rgba(128, 128, 128, 0.22));
            border-radius: 14px;
            padding: 12px 14px;
            font-family: system-ui, -apple-system, sans-serif;
        ">
            <div style="
                font-size: 13px;
                font-weight: 700;
                letter-spacing: 0.03em;
                text-transform: uppercase;
                opacity: 0.85;
                margin-bottom: 10px;
            ">
                {escape(title)}
            </div>
            <div style="
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: 10px;
            ">
                {cards}
            </div>
        </section>
        """)
    return f"""
    <div style="
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 14px;
    ">
        {"".join(areas)}
    </div>
    """


def render_live_tiles() -> None:
    def _body() -> None:
        ds = require_dataset()
        render_page_header("Live sensor readings", ds)
        st.html(tiles_board_html(live_tiles(ds)))

    run_with_live_refresh(_body)
