"""Light/dark mode toggle, slim 60px sidebar icon rail and global CSS."""
import streamlit as st

_LIGHT_THEME_CSS = """
    :root {
        --app-bg: #f5f5f0;
        --sidebar-bg: #ffffff;
        --text-main: #0f1f2b;
        --area-bg: rgba(15, 31, 43, 0.04);
        --surface-bg: #ffffff;
        --surface-border: #dfe4ea;
        --chart-border: #dfe4ea;
    }
    [data-testid="stAppViewContainer"],
    .stApp {
        background-color: var(--app-bg) !important;
        color: var(--text-main) !important;
    }
    section[data-testid="stSidebar"],
    section[data-testid="stSidebar"] > div:first-child {
        background-color: var(--sidebar-bg) !important;
    }
    section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"] span,
    section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"] svg,
    [data-testid="stSidebarUserContent"] button {
        color: #0f1f2b !important;
    }
    [data-testid="stSelectbox"] label,
    [data-testid="stSelectbox"] p {
        color: #334155 !important;
    }
    [data-testid="stSelectbox"] [data-baseweb="select"] > div {
        background-color: #ffffff !important;
        border-color: #cbd5e1 !important;
        color: #0f1f2b !important;
    }
    [data-testid="stSelectbox"] [data-baseweb="select"] svg {
        fill: #334155 !important;
    }
    [data-baseweb="popover"] ul,
    [data-baseweb="popover"] [role="listbox"] {
        background-color: #ffffff !important;
        border: 1px solid #cbd5e1 !important;
    }
    [data-baseweb="popover"] li,
    [data-baseweb="popover"] [role="option"] {
        color: #0f1f2b !important;
        background-color: #ffffff !important;
    }
    [data-baseweb="popover"] [role="option"]:hover,
    [data-baseweb="popover"] [aria-selected="true"] {
        background-color: #edf2f7 !important;
    }
    [data-testid="stElementToolbarButtonContainer"] {
        background-color: #ffffff !important;
        border: 1px solid #dfe4ea !important;
        color: #334155 !important;
    }
    [data-testid="stElementToolbarButtonContainer"] button {
        color: #334155 !important;
    }
"""

_DARK_THEME_CSS = """
    :root {
        --area-bg: rgba(128, 128, 128, 0.08);
        --surface-bg: rgba(128, 128, 128, 0.08);
        --surface-border: rgba(128, 128, 128, 0.22);
        --chart-border: transparent;
    }
"""

_CHROME_CSS = """
    [data-testid="stDecoration"],
    [data-testid="stAppDeployButton"],
    [data-testid="stMainMenu"],
    [data-testid="stToolbarActions"],
    [data-testid="stHeader"],
    [data-testid="stSidebarHeader"],
    [data-testid="stSidebarCollapseButton"],
    [data-testid="stExpandSidebarButton"],
    [data-testid="stSidebarResizeHandle"],
    [data-testid="stSidebarNavSeparator"] {
        display: none !important;
    }
    section[data-testid="stSidebar"],
    section[data-testid="stSidebar"] > div:first-child {
        width: 60px !important;
        min-width: 60px !important;
        max-width: 60px !important;
        transform: none !important;
        margin-left: 0 !important;
        border-right: 1px solid rgba(128, 128, 128, 0.2);
    }
    [data-testid="stSidebarContent"] {
        display: flex !important;
        flex-direction: column !important;
        height: 100vh !important;
        overflow: hidden !important;
    }
    [data-testid="stSidebarNav"] {
        padding-top: 0.9rem;
    }
    ul[data-testid="stSidebarNavItems"] {
        padding: 0 !important;
        margin: 0 !important;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 8px;
    }
    [data-testid="stSidebarNavLinkContainer"] {
        width: 100%;
        display: flex;
        justify-content: center;
    }
    a[data-testid="stSidebarNavLink"] {
        box-sizing: border-box !important;
        width: 40px !important;
        min-width: 40px !important;
        max-width: 40px !important;
        height: 40px !important;
        min-height: 40px !important;
        max-height: 40px !important;
        padding: 0 !important;
        margin: 0 auto !important;
        display: flex !important;
        align-items: center;
        justify-content: center;
        border: 1px solid rgba(128, 128, 128, 0.24);
        border-radius: 10px;
        transition: background 0.15s ease, border-color 0.15s ease;
    }
    a[data-testid="stSidebarNavLink"] > :nth-child(2) {
        display: none !important;
    }
    a[data-testid="stSidebarNavLink"] > :first-child {
        margin: 0 !important;
    }
    a[data-testid="stSidebarNavLink"]:hover {
        background: rgba(128, 128, 128, 0.16);
        border-color: rgba(128, 128, 128, 0.45);
    }
    a[data-testid="stSidebarNavLink"][aria-current="page"] {
        background: rgba(15, 118, 110, 0.26);
        border-color: rgba(20, 184, 166, 0.7);
    }
    [data-testid="stSidebarUserContent"] {
        padding: 0 !important;
        margin: 0 !important;
    }
    [data-testid="stSidebarUserContent"] button {
        position: fixed !important;
        left: 10px !important;
        bottom: 14px !important;
        z-index: 1000 !important;
        box-sizing: border-box !important;
        width: 40px !important;
        min-width: 40px !important;
        max-width: 40px !important;
        height: 40px !important;
        min-height: 40px !important;
        max-height: 40px !important;
        padding: 0 !important;
        margin: 0 !important;
        border-radius: 10px !important;
        border: 1px solid rgba(128, 128, 128, 0.24) !important;
        background: transparent !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
    }
    [data-testid="stSidebarUserContent"] button > div {
        gap: 0 !important;
        margin: 0 !important;
    }
    [data-testid="stSidebarUserContent"] button p {
        display: none !important;
    }
    [data-testid="stSidebarUserContent"] button:hover {
        background: rgba(128, 128, 128, 0.16) !important;
        border-color: rgba(128, 128, 128, 0.45) !important;
    }
    [data-testid="stVegaLiteChart"] {
        background: #ffffff;
        border: 1px solid var(--chart-border, transparent);
        border-radius: 12px;
        padding: 0 4px 2px 6px;
        overflow: hidden;
    }
    [data-testid="stElementContainer"]:has([data-testid="stVegaLiteChart"]) {
        overflow: visible !important;
    }
    [data-testid="stElementContainer"]:has([data-testid="stVegaLiteChart"]) [data-testid="stElementToolbar"] {
        top: 0 !important;
        right: -46px !important;
        padding: 0 0 0 12px !important;
        opacity: 0 !important;
        pointer-events: none;
        transition: opacity 0.15s ease !important;
        z-index: 20 !important;
    }
    [data-testid="stElementContainer"]:has([data-testid="stVegaLiteChart"]):hover [data-testid="stElementToolbar"],
    [data-testid="stElementContainer"]:has([data-testid="stVegaLiteChart"]) [data-testid="stElementToolbar"]:hover {
        opacity: 1 !important;
        pointer-events: auto;
    }
    [data-testid="stElementContainer"]:has([data-testid="stVegaLiteChart"]) [data-testid="stElementToolbarButtonContainer"] {
        flex-direction: column !important;
        gap: 2px;
        padding: 4px !important;
        border-radius: 10px;
    }
    div[data-testid="stMainBlockContainer"],
    .block-container {
        padding: 1.2rem 2rem 1rem 2rem;
    }
"""


def _toggle_theme() -> None:
    st.session_state["theme"] = "light" if st.session_state["theme"] == "dark" else "dark"


def setup_theme_and_chrome() -> None:
    """Render the bottom-left theme toggle button and inject layout/theme CSS."""
    if "theme" not in st.session_state:
        st.session_state["theme"] = "dark"

    is_light = st.session_state["theme"] == "light"
    with st.sidebar:
        st.button(
            "",
            icon=":material/dark_mode:" if is_light else ":material/light_mode:",
            help="Switch to dark mode" if is_light else "Switch to light mode",
            key="theme_toggle",
            on_click=_toggle_theme,
        )

    theme_css = _LIGHT_THEME_CSS if is_light else _DARK_THEME_CSS
    st.html(f"<style>{theme_css}{_CHROME_CSS}</style>")
