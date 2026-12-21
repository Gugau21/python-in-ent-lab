"""Shared dataset loading, live refresh, page header, Altair styling and summary card helpers."""
import json
import threading
from collections.abc import Callable, Sequence
from datetime import datetime
from html import escape
from pathlib import Path

import altair as alt
import streamlit as st

from viz import LEVEL_COLORS, Dataset, Tile, build_dataset, refresh

DATA_DIR = Path("generated")
MIN_REFRESH_SECONDS = 1.0
MAX_REFRESH_SECONDS = 60.0


def _data_version(folder: Path) -> tuple[int, int]:
    """Return (mtime_ns, size) of the primary readings file so the cache invalidates on new rows."""
    for name in ("readings_wide.csv", "readings.csv", "readings.jsonl"):
        path = folder / name
        if path.exists():
            stat = path.stat()
            return stat.st_mtime_ns, stat.st_size
    return (0, 0)


def _read_metadata(folder: Path = DATA_DIR) -> dict:
    meta_path = folder / "metadata.json"
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _parse_speed(arguments: Sequence[str]) -> float:
    for idx, arg in enumerate(arguments):
        if arg == "--speed" and idx + 1 < len(arguments):
            try:
                value = float(arguments[idx + 1])
                if value > 0:
                    return value
            except ValueError:
                pass
        elif arg.startswith("--speed="):
            try:
                value = float(arg.split("=", 1)[1])
                if value > 0:
                    return value
            except ValueError:
                pass
    return 1.0


def is_live_dataset(folder: Path = DATA_DIR) -> bool:
    """True if metadata.json indicates the dataset was started with --live."""
    return bool(_read_metadata(folder).get("live_from"))


def live_refresh_interval(folder: Path = DATA_DIR) -> float | None:
    """Derive Streamlit refresh seconds from metadata.json (60 * every_minutes / speed), or None if static."""
    meta = _read_metadata(folder)
    if not meta.get("live_from"):
        return None
    every_minutes = float(meta.get("every_minutes") or 1)
    speed = _parse_speed(meta.get("arguments") or ())
    interval = 60.0 * every_minutes / speed
    return max(MIN_REFRESH_SECONDS, min(interval, MAX_REFRESH_SECONDS))


class SharedDataset:
    """One Dataset for every browser session: read once, then only the rows the generator adds.

    The first call reads the whole folder (seconds for a month). Later calls do
    nothing while the readings file is unchanged, and in live mode `refresh`
    reads just the new rows (milliseconds). The lock makes sessions that refresh
    at the same moment wait for one read instead of reading twice. Pages only
    read the Dataset (pandas copy-on-write keeps it unchanged), so sharing it is safe.
    """

    def __init__(self, folder: Path):
        self.folder = folder
        self._lock = threading.Lock()
        self._dataset: Dataset | None = None
        self._version: tuple[int, int] | None = None

    def get(self) -> Dataset:
        with self._lock:
            version = _data_version(self.folder)  # taken first: rows written during the read wait for the next call
            if self._dataset is None:
                self._dataset = build_dataset(self.folder)
            elif version != self._version:
                self._dataset = refresh(self._dataset)
            self._version = version
            return self._dataset


@st.cache_resource(show_spinner=False)
def shared_dataset(folder: str) -> SharedDataset:
    return SharedDataset(Path(folder))


def require_dataset() -> Dataset:
    if not DATA_DIR.exists():
        st.error("No data in `generated/`. Run `uv run generate.py --end 2026-12-20T20:00` first.")
        st.stop()
    return shared_dataset(str(DATA_DIR)).get()


def run_with_live_refresh(render_fn: Callable[[], None], *, every: float | None = None) -> None:
    """Render a page body, auto-refreshing at the generator's live cadence when --live is active."""
    interval = live_refresh_interval() if every is None else every

    @st.fragment(run_every=interval)
    def _live_body() -> None:
        render_fn()

    _live_body()


def badge_text(tile: Tile) -> str:
    """Short status badge text shared across Live tiles and Room floor plan."""
    if tile.status is None:
        return ""
    label, advice = tile.status.label, tile.status.advice
    if advice and len(label) + len(advice) <= 22:
        return f"{label} · {advice.lower()}"
    return label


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


def render_page_header(title: str, ds) -> None:
    latest = ds.last.to_pydatetime() if ds.last is not None else None
    dataset_end = datetime.fromisoformat(ds.metadata["end"]) if ds.metadata.get("end") else None
    is_live = bool(ds.metadata.get("live_from"))

    if latest is None:
        subtitle = ""
    elif is_live:
        subtitle = f"Latest reading: {latest.strftime('%b')} {latest.day}, {latest.strftime('%H:%M')}"
    else:
        subtitle = f"Latest reading: {format_relative_time(latest, fallback_now=dataset_end)}"

    live_pill = (
        """
        <span style="
            display: inline-flex;
            align-items: center;
            gap: 5px;
            background: rgba(16, 185, 129, 0.16);
            color: #10b981;
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 0.05em;
            padding: 2px 8px;
            border-radius: 999px;
        ">
            <span style="width: 6px; height: 6px; border-radius: 999px; background: #10b981;"></span>
            LIVE
        </span>
        """
        if is_live
        else ""
    )

    st.html(
        f"""
        <div style="
            display: flex;
            align-items: center;
            justify-content: flex-start;
            flex-wrap: wrap;
            gap: 12px;
            margin-bottom: 12px;
            font-family: system-ui, -apple-system, sans-serif;
        ">
            <h2 style="margin: 0; font-size: 24px; font-weight: 700;">{escape(title)}</h2>
            {live_pill}
            <span style="font-size: 13px; opacity: 0.7;">{escape(subtitle)}</span>
        </div>
        """
    )


def is_dark_theme() -> bool:
    return st.session_state.get("theme", "dark") != "light"


def style_light_chart(chart: alt.Chart, *, right_pad: int = 12, has_bands: bool = True) -> alt.Chart:
    dark = is_dark_theme()
    return (
        chart.properties(
            padding={"left": 12, "top": 6, "right": right_pad, "bottom": 6},
        )
        .configure(
            background="transparent" if dark else "#ffffff",
            font="system-ui, -apple-system, sans-serif",
        )
        .configure_view(stroke=None)
        .configure_axis(
            labelColor="#f1f5f9" if dark else "#334155",
            titleColor="#f1f5f9" if dark else "#334155",
            labelFontSize=12,
            titleFontSize=12,
            titlePadding=10,
            gridColor="rgba(255, 255, 255, 0.10)" if (dark and not has_bands) else "rgba(15, 23, 42, 0.08)",
            domainColor="rgba(255, 255, 255, 0.22)" if dark else "#cbd5e1",
            tickColor="rgba(255, 255, 255, 0.28)" if dark else "#cbd5e1",
        )
    )


def summary_panel_html(
    *,
    caption: str,
    value_text: str,
    unit: str,
    badge: str,
    level: str,
    badge_bg: str | None = None,
    badge_fg: str | None = None,
    shows: str = "",
    todo: str = "",
    stats: Sequence[tuple[str, str]] = (),
    footnote: str = "",
) -> str:
    colors = LEVEL_COLORS[level]
    bg = badge_bg or colors["background"]
    fg = badge_fg or colors["text"]
    badge_html = (
        f"""
        <span style="
            display: inline-block;
            background: {bg};
            color: {fg};
            font-size: 12px;
            font-weight: 700;
            padding: 4px 12px;
            border-radius: 999px;
            margin-bottom: 16px;
        ">{escape(badge)}</span>
        """
        if badge
        else ""
    )

    extra_blocks = []
    if shows:
        extra_blocks.append(
            f"""
            <div style="margin-bottom: 14px;">
                <div style="font-size: 11px; font-weight: 700; letter-spacing: 0.05em; color: #0f766e; text-transform: uppercase; margin-bottom: 4px;">
                    What the graph shows
                </div>
                <div style="font-size: 13px; line-height: 1.5; opacity: 0.85;">{escape(shows)}</div>
            </div>
            """
        )
    if todo:
        extra_blocks.append(
            f"""
            <div style="margin-bottom: 14px;">
                <div style="font-size: 11px; font-weight: 700; letter-spacing: 0.05em; color: #0f766e; text-transform: uppercase; margin-bottom: 4px;">
                    What to do
                </div>
                <div style="font-size: 13px; font-weight: 700; line-height: 1.45;">{escape(todo)}</div>
            </div>
            """
        )
    if stats:
        stat_rows = "".join(
            f"""
            <div style="display: flex; justify-content: space-between; padding: 6px 0; border-top: 1px solid rgba(128,128,128,0.2); font-size: 13px;">
                <span style="opacity: 0.7;">{escape(k)}</span>
                <span style="font-weight: 700;">{escape(v)}</span>
            </div>
            """
            for k, v in stats
        )
        extra_blocks.append(f'<div style="margin-top: 8px;">{stat_rows}</div>')

    foot_html = (
        f'<div style="font-size: 11px; opacity: 0.6; margin-top: 12px; line-height: 1.4;">{escape(footnote)}</div>'
        if footnote
        else ""
    )

    return f"""
    <div style="
        background: var(--surface-bg, rgba(128, 128, 128, 0.08));
        border: 1px solid var(--surface-border, rgba(128, 128, 128, 0.22));
        border-radius: 14px;
        padding: 14px 16px;
        font-family: system-ui, -apple-system, sans-serif;
    ">
        <div style="font-size: 11px; font-weight: 700; letter-spacing: 0.04em; opacity: 0.7; text-transform: uppercase;">
            {escape(caption)}
        </div>
        <div style="margin: 5px 0 8px; display: flex; align-items: baseline; gap: 5px;">
            <span style="font-size: 34px; font-weight: 800; line-height: 1;">{escape(value_text)}</span>
            <span style="font-size: 14px; font-weight: 600; opacity: 0.75;">{escape(unit)}</span>
        </div>
        {badge_html}
        {"".join(extra_blocks)}
        {foot_html}
    </div>
    """
