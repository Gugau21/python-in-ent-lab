"""Stage 4: Streamlit UI modules (pages, charts, theme)."""
from .floor_plan import floor_plan_html, render_floor_plan
from .theme import setup_theme_and_chrome
from .tiles import render_live_tiles, tile_html, tiles_board_html
from .timeline import render_metric_over_time, timeline_altair_chart, zones_legend_html
from .vpd import render_vpd_comfort, vpd_altair_chart, vpd_zones_legend_html

__all__ = [
    "floor_plan_html",
    "render_floor_plan",
    "render_live_tiles",
    "render_metric_over_time",
    "render_vpd_comfort",
    "setup_theme_and_chrome",
    "tile_html",
    "tiles_board_html",
    "timeline_altair_chart",
    "vpd_altair_chart",
    "vpd_zones_legend_html",
    "zones_legend_html",
]
