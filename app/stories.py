"""Turn scenario records into chart lines, headline numbers and event markers."""
from dataclasses import dataclass

import pandas as pd

from app.charts import BLUE, ORANGE, OUTDOOR_GREY, ROOM_COLOURS, Line

CO2_BAD = 1400  # ppm; above this people report headaches and poor sleep
SMOKE_ALARM = 4.0  # % obs/m; a typical optical smoke alarm sensitivity


@dataclass(frozen=True)
class Story:
    """What the Scenarios page offers: one scenario, or two variants to compare."""

    key: str
    title: str
    variants: tuple[tuple[str, str], ...]  # (scenario key, short label)
    focus_room: str
    numbers: tuple[str, ...]  # names from headline(), in display order
    outdoor_charts: bool = False  # chart balcony-only metrics (pressure, PM2.5)?


STORIES = [
    Story("office_day", "Office: a day with the window closed",
          (("office_day", "Office"),), "office",
          ("Peak CO₂", "Minutes above 1400 ppm", "Lowest temperature")),
    Story("bedroom", "Bedroom: window closed vs ajar at night",
          (("bedroom_closed", "Window closed"), ("bedroom_ajar", "Window ajar")), "bedroom",
          ("Peak CO₂", "Minutes above 1400 ppm", "Lowest temperature")),
    Story("kitchen", "Kitchen: cooking with and without ventilation",
          (("kitchen_no_vent", "No ventilation"), ("kitchen_vent", "Window ajar + hood")),
          "kitchen", ("Peak temperature", "Peak smoke", "Minutes above smoke alarm",
                      "Peak CO₂")),
    Story("weather_front", "Weather front: barometer, cold and dust",
          (("weather_front", "Flat"),), "office",
          ("Pressure drop", "Coldest outdoors", "Peak PM2.5 outdoors", "Lowest temperature"),
          outdoor_charts=True),
]
VARIANT_COLOURS = (ORANGE, BLUE)  # the problem first, the fix second


def series(frame: pd.DataFrame, room: str, metric: str) -> pd.DataFrame:
    return frame[(frame["room"] == room) & (frame["metric"] == metric)]


def room_lines(frame: pd.DataFrame, metric: str) -> list[Line]:
    """One line per room that measures the metric; the balcony stands for outdoors."""
    lines = []
    for room in sorted(frame.loc[frame["metric"] == metric, "room"].unique(),
                       key=lambda r: (r == "balcony", r)):
        label = "Outdoor (balcony)" if room == "balcony" else room.capitalize()
        lines.append(Line(label, series(frame, room, metric),
                          ROOM_COLOURS.get(room, BLUE),
                          "dot" if room == "balcony" else "solid"))
    return lines


def variant_lines(frames: list[tuple[str, pd.DataFrame]], room: str, metric: str) -> list[Line]:
    """The same room and metric in each variant, problem in orange, fix in blue."""
    return [Line(label, series(frame, room, metric), VARIANT_COLOURS[i % 2])
            for i, (label, frame) in enumerate(frames)]


def merge_events(*event_lists: list[dict]) -> list[dict]:
    """Combine events of several variants; labels at the same moment share a marker."""
    by_time: dict[str, list[str]] = {}
    for events in event_lists:
        for event in events:
            labels = by_time.setdefault(event["time"], [])
            if event["label"] not in labels:
                labels.append(event["label"])
    return [{"time": t, "label": " / ".join(labels)} for t, labels in sorted(by_time.items())]


def headline(frame: pd.DataFrame, room: str) -> dict[str, str]:
    """Every number that can tell a story about one room (and the outdoors)."""
    numbers = {}
    co2 = series(frame, room, "co2")["value"]
    if not co2.empty:
        numbers["Peak CO₂"] = f"{co2.max():.0f} ppm"
        numbers["Minutes above 1400 ppm"] = f"{int((co2 > CO2_BAD).sum())}"
    temperature = series(frame, room, "temperature")["value"]
    if not temperature.empty:
        numbers["Lowest temperature"] = f"{temperature.min():.1f} °C"
        numbers["Peak temperature"] = f"{temperature.max():.1f} °C"
    smoke = series(frame, room, "smoke")["value"]
    if not smoke.empty:
        numbers["Peak smoke"] = f"{smoke.max():.1f} % obs/m"
        numbers["Minutes above smoke alarm"] = f"{int((smoke > SMOKE_ALARM).sum())}"
    pressure = series(frame, "balcony", "pressure")["value"]
    if not pressure.empty:
        numbers["Pressure drop"] = f"{pressure.max() - pressure.min():.1f} hPa"
    outdoor = series(frame, "balcony", "temperature")["value"]
    if not outdoor.empty:
        numbers["Coldest outdoors"] = f"{outdoor.min():.1f} °C"
    pm25 = series(frame, "balcony", "pm25")["value"]
    if not pm25.empty:
        numbers["Peak PM2.5 outdoors"] = f"{pm25.max():.0f} µg/m³"
    return numbers


__all__ = ["OUTDOOR_GREY", "STORIES", "Story", "headline", "merge_events", "room_lines",
           "series", "variant_lines"]
