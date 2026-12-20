"""Stage 4: Streamlit dashboard entrypoint for Smart Home Room Sensors.

Run with:
    uv run streamlit run app.py
"""
import streamlit as st

from ui import (
    render_floor_plan,
    render_live_tiles,
    render_metric_over_time,
    render_vpd_comfort,
    setup_theme_and_chrome,
)

st.set_page_config(
    page_title="Smart Home Room Sensors",
    layout="wide",
    initial_sidebar_state="expanded",
)

setup_theme_and_chrome()

LIVE_PAGE = st.Page(render_live_tiles, title="Live tiles", icon=":material/grid_view:", url_path="live", default=True)
FLOOR_PLAN_PAGE = st.Page(render_floor_plan, title="Room floor plan", icon=":material/home:", url_path="floor-plan")
OVER_TIME_PAGE = st.Page(render_metric_over_time, title="Metric over time", icon=":material/show_chart:", url_path="over-time")
VPD_PAGE = st.Page(render_vpd_comfort, title="VPD comfort", icon=":material/water_drop:", url_path="vpd")

current_page = st.navigation([LIVE_PAGE, FLOOR_PLAN_PAGE, OVER_TIME_PAGE, VPD_PAGE])
current_page.run()
