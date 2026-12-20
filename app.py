"""Stage 4: Streamlit dashboard for Smart Home Room Sensors.

Run with:
    uv run streamlit run app.py
"""
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from html import escape
from pathlib import Path

import streamlit as st

from viz import LEVEL_COLORS, Tile, build_dataset, live_tiles

DATA_DIR = Path("generated")

_METRIC_GROUPS: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("Temperature", ("temperature",), False),
    ("Humidity", ("humidity",), False),
    ("CO₂", ("co2",), False),
    ("Smoke, Pressure & PM2.5", ("smoke", "pressure", "pm25"), True),
)

st.set_page_config(
    page_title="Smart Home Room Sensors",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_data(ttl=60)
def load_dataset(folder: str):
    return build_dataset(folder)


def format_relative_time(
    moment: datetime,
    *,
    now: datetime | None = None,
    fallback_now: datetime | None = None,
) -> str:
    """Format a timestamp as a short readable label like '1 minute ago'."""
    ref = now if now is not None else datetime.now(moment.tzinfo)
    if moment > ref and fallback_now is not None:
        ref = fallback_now
    seconds = (ref - moment).total_seconds()
    if seconds < 0 or seconds >= 7 * 86400:
        return f"{moment.strftime('%b')} {moment.day}, {moment.strftime('%H:%M')}"
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        minutes = int(seconds // 60)
        return "1 minute ago" if minutes == 1 else f"{minutes} minutes ago"
    if seconds < 86400:
        hours = int(seconds // 3600)
        return "1 hour ago" if hours == 1 else f"{hours} hours ago"
    days = int(seconds // 86400)
    return "1 day ago" if days == 1 else f"{days} days ago"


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
        background: #ffffff;
        border-radius: 10px;
        border-left: 4px solid {accent};
        box-shadow: 0 1px 4px rgba(15, 23, 42, 0.08);
        padding: 10px 14px;
        font-family: system-ui, -apple-system, sans-serif;
    ">
        <div style="color: #5b6770; font-size: 12px; font-weight: 600; margin-bottom: 4px;">
            {header}
        </div>
        <div style="display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 8px;">
            <div style="display: flex; align-items: baseline; gap: 5px;">
                <span style="color: #0f1f2b; font-size: 28px; font-weight: 800; line-height: 1.05;">
                    {escape(tile.value_text)}
                </span>
                <span style="color: #5b6770; font-size: 14px; font-weight: 600;">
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
            background: rgba(128, 128, 128, 0.08);
            border: 1px solid rgba(128, 128, 128, 0.22);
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
    if not DATA_DIR.exists():
        st.error("No data in `generated/`. Run `uv run generate.py --end 2026-12-20T20:00` first.")
        st.stop()

    ds = load_dataset(str(DATA_DIR))
    tiles = live_tiles(ds)
    latest = ds.last.to_pydatetime() if ds.last is not None else None
    dataset_end = datetime.fromisoformat(ds.metadata["end"]) if ds.metadata.get("end") else None
    subtitle = (
        f"Latest reading: {format_relative_time(latest, fallback_now=dataset_end)}"
        if latest
        else ""
    )

    st.html(
        f"""
        <div style="
            display: flex;
            align-items: baseline;
            justify-content: flex-start;
            flex-wrap: wrap;
            gap: 12px;
            margin-bottom: 12px;
            font-family: system-ui, -apple-system, sans-serif;
        ">
            <h2 style="margin: 0; font-size: 24px; font-weight: 700;">Live sensor readings</h2>
            <span style="font-size: 13px; opacity: 0.7;">{subtitle}</span>
        </div>
        """
    )
    st.html(tiles_board_html(tiles))


def render_placeholder(title: str) -> None:
    st.markdown(f"### {title}")
    st.info("Not implemented yet.")


def render_floor_plan() -> None:
    render_placeholder("Room floor plan")


def render_metric_over_time() -> None:
    render_placeholder("Metric over time")


def render_vpd_comfort() -> None:
    render_placeholder("VPD comfort")


# Hide Deploy/menu chrome, keep sidebar open/hide button top-left, style nav as 4 rectangles.
st.html(
    """
    <style>
        [data-testid="stDecoration"],
        [data-testid="stAppDeployButton"],
        [data-testid="stMainMenu"],
        [data-testid="stToolbarActions"] {
            display: none !important;
        }
        header[data-testid="stHeader"] {
            background: transparent;
        }
        [data-testid="stSidebarHeader"] {
            display: flex !important;
            justify-content: flex-start !important;
        }
        [data-testid="stSidebarCollapseButton"] {
            order: -1;
            margin-right: auto;
            margin-left: 0;
        }
        [data-testid="stSidebarCollapseButton"],
        [data-testid="stExpandSidebarButton"] {
            opacity: 1 !important;
            visibility: visible !important;
        }
        [data-testid="stExpandSidebarButton"],
        [data-testid="stSidebarCollapseButton"] button {
            border: 1px solid rgba(128, 128, 128, 0.35);
            border-radius: 8px;
        }
        ul[data-testid="stSidebarNavItems"] {
            padding-top: 0.25rem;
            display: flex;
            flex-direction: column;
            gap: 6px;
        }
        a[data-testid="stSidebarNavLink"] {
            border: 1px solid rgba(128, 128, 128, 0.24);
            border-radius: 10px;
            padding: 0.55rem 0.85rem;
            transition: background 0.15s ease, border-color 0.15s ease;
        }
        a[data-testid="stSidebarNavLink"]:hover {
            background: rgba(128, 128, 128, 0.14);
            border-color: rgba(128, 128, 128, 0.42);
        }
        a[data-testid="stSidebarNavLink"][aria-current="page"] {
            background: rgba(15, 118, 110, 0.22);
            border-color: rgba(20, 184, 166, 0.65);
            font-weight: 600;
        }
        div[data-testid="stMainBlockContainer"],
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 1rem;
        }
    </style>
    """
)

pages = [
    st.Page(render_live_tiles, title="Live tiles", icon=":material/grid_view:", url_path="live", default=True),
    st.Page(render_floor_plan, title="Room floor plan", icon=":material/home:", url_path="floor-plan"),
    st.Page(render_metric_over_time, title="Metric over time", icon=":material/show_chart:", url_path="over-time"),
    st.Page(render_vpd_comfort, title="VPD comfort", icon=":material/water_drop:", url_path="vpd"),
]

current_page = st.navigation(pages)
current_page.run()
