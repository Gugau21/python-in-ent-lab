"""What the flat contains: rooms, sensors and units.

Everything here comes from our presentation (py-in-the-ent.pptx):
4 rooms, 6 sensor types, 14 data streams (slides 2-3).

The generator imports from this module, so a unit or a room is written down
exactly once.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    key: str           # name used in the data files
    label: str         # name shown to people
    unit: str          # unit written to the data files (ASCII, see docs/ARCHITECTURE.md)
    display_unit: str  # unit shown to people
    decimals: int      # decimals written to the data files


@dataclass(frozen=True)
class Room:
    key: str
    label: str
    sensor_id: str
    metrics: tuple[str, ...]
    purpose: str
    outdoor: bool = False


METRICS: dict[str, Metric] = {
    m.key: m
    for m in (
        Metric("temperature", "Temperature", "C", "°C", 2),
        Metric("humidity", "Humidity", "%", "%", 1),
        Metric("co2", "CO₂", "ppm", "ppm", 0),
        Metric("smoke", "Smoke density", "%obs/m", "% obs/m", 2),
        Metric("pressure", "Pressure", "hPa", "hPa", 1),
        Metric("pm25", "PM2.5", "ug/m3", "µg/m³", 1),
    )
}

ROOMS: dict[str, Room] = {
    r.key: r
    for r in (
        Room("office", "Office", "station-office", ("temperature", "humidity", "co2"), "desk work"),
        Room("bedroom", "Bedroom", "station-bedroom", ("temperature", "humidity", "co2"), "sleep"),
        Room(
            "kitchen", "Kitchen", "station-kitchen",
            ("temperature", "humidity", "co2", "smoke"), "cooking",
        ),
        Room(
            "balcony", "Balcony", "station-balcony",
            ("temperature", "humidity", "pressure", "pm25"), "outdoor reference", outdoor=True,
        ),
    )
}

INDOOR_ROOMS: tuple[str, ...] = tuple(k for k, r in ROOMS.items() if not r.outdoor)

#: The 14 data streams as (room, metric), in a fixed order.
STREAMS: tuple[tuple[str, str], ...] = tuple(
    (room.key, metric) for room in ROOMS.values() for metric in room.metrics
)

#: Column names of readings_wide.csv, one per stream: "office_co2", "balcony_pm25", ...
COLUMNS: tuple[str, ...] = tuple(f"{room}_{metric}" for room, metric in STREAMS)
