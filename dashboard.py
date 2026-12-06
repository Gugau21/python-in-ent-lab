"""Streamlit dashboard for the room-sensor project.

    uv run streamlit run dashboard.py

Three pages: Scenarios (whole stories with events), Live (a replay that grows
while simulate.py runs) and Calibration (the course's processing on any file).
"""
import streamlit as st

st.set_page_config(page_title="Room sensors", page_icon="🌡️", layout="wide")
pages = [st.Page("app/page_scenarios.py", title="Scenarios", icon="📖", default=True),
         st.Page("app/page_live.py", title="Live", icon="📡", url_path="live"),
         st.Page("app/page_calibration.py", title="Calibration", icon="🎚️",
                 url_path="calibration")]
st.navigation(pages).run()
