"""Stage 3: turn the readers' records into data for the graphics (see docs/ARCHITECTURE.md, part 3).

    from viz import build_dataset, refresh, live_tiles, room_plan, metric_timeline, vpd_chart, story_scenarios

    ds = build_dataset("generated")          # = pipe("generated", load, to_frames, clean)
    ds = refresh(ds)                         # live mode: add only the rows written since
    tiles = live_tiles(ds)                   # graphic 01: 14 Tiles
    rooms = room_plan(ds)                    # graphic 02: 4 RoomCards
    pm25 = metric_timeline(ds, "balcony", "pm25", last=timedelta(days=1))   # graphic 03
    vpd = vpd_chart(ds)                      # graphic 04
    scenarios = story_scenarios(ds)          # slides 8-11

Everything returned is data (pandas DataFrames and frozen dataclasses). Nothing
here draws or imports Streamlit, so it runs and is tested without a browser.
"""
from .graphics import (
    CHANGE_PERIOD, MAX_POINTS, Point, RoomCard, Tile, Timeline, VpdChart, latest, live_tiles, metric_timeline,
    point_at, room_plan, room_timelines, vpd_chart,
)
from .pipeline import READINGS_FILES, Dataset, RawData, build_dataset, clean, load, pipe, refresh, to_frames, window
from .rules import (
    ACT, ATTENTION, CO2_ZONES, COMFORT_BOX, INDOOR_TEMPERATURE_ZONES, LEVEL_COLORS, LEVELS, OK, PM25_ZONES,
    SMOKE_ALARM, VPD_ZONES, Box, Status, Zone, classify, format_value, humidity_at_vpd, smoke_zones,
    status_for, vpd_kpa, worst_level, zones_for,
)
from .scenarios import Mark, Scenario, story_scenarios

__all__ = [
    # pipeline
    "READINGS_FILES", "Dataset", "RawData", "build_dataset", "clean", "load", "pipe", "refresh", "to_frames",
    "window",
    # graphics
    "CHANGE_PERIOD", "MAX_POINTS", "Point", "RoomCard", "Tile", "Timeline", "VpdChart",
    "latest", "live_tiles", "metric_timeline", "point_at", "room_plan", "room_timelines", "vpd_chart",
    # scenarios
    "Mark", "Scenario", "story_scenarios",
    # rules
    "ACT", "ATTENTION", "OK", "LEVELS", "LEVEL_COLORS", "CO2_ZONES", "COMFORT_BOX", "INDOOR_TEMPERATURE_ZONES",
    "PM25_ZONES", "SMOKE_ALARM", "VPD_ZONES", "Box", "Status", "Zone", "classify", "format_value",
    "humidity_at_vpd", "smoke_zones", "status_for", "vpd_kpa", "worst_level", "zones_for",
]
