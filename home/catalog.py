"""What the flat contains: rooms, their sensors, metric units and comfort zones.

The simulator and the dashboard both import this module, so a room or a
threshold is defined in exactly one place.
"""
from dataclasses import dataclass
from math import inf


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str          # unit written to the data file (ASCII)
    display_unit: str  # unit shown to people
    decimals: int


@dataclass(frozen=True)
class Room:
    key: str
    label: str
    sensor_id: str
    metrics: tuple[str, ...]
    volume_m3: float = 30.0
    outdoor: bool = False


@dataclass(frozen=True)
class Zone:
    low: float
    high: float
    label: str
    status: str  # good / warning / serious / critical / info


METRICS: dict[str, Metric] = {
    m.key: m
    for m in (
        Metric("temperature", "Temperature", "C", "°C", 1),
        Metric("humidity", "Humidity", "%", "%", 0),
        Metric("co2", "CO₂", "ppm", "ppm", 0),
        Metric("smoke", "Smoke density", "%obs/m", "% obs/m", 2),
        Metric("pressure", "Pressure", "hPa", "hPa", 1),
        Metric("pm25", "PM2.5", "ug/m3", "µg/m³", 0),
    )
}

ROOMS: dict[str, Room] = {
    r.key: r
    for r in (
        Room("office", "Office", "station-office", ("temperature", "humidity", "co2"), 30.0),
        Room("bedroom", "Bedroom", "station-bedroom", ("temperature", "humidity", "co2"), 35.0),
        Room(
            "kitchen", "Kitchen", "station-kitchen",
            ("temperature", "humidity", "co2", "smoke"), 25.0,
        ),
        Room(
            "balcony", "Balcony", "station-balcony",
            ("temperature", "humidity", "co2", "pressure", "pm25"), outdoor=True,
        ),
    )
}

INDOOR_ROOMS = tuple(k for k, r in ROOMS.items() if not r.outdoor)

# Zones are the "what does this number mean" layer of every chart.
CO2_ZONES = (
    Zone(0, 800, "Fresh", "good"),
    Zone(800, 1400, "Stuffy", "warning"),
    Zone(1400, inf, "Bad: headache, poor sleep", "critical"),
)
PM25_ZONES = (  # WHO 2021 daily guideline is 15 µg/m³
    Zone(0, 15, "Good", "good"),
    Zone(15, 35, "Moderate", "warning"),
    Zone(35, 55, "Unhealthy for sensitive groups", "serious"),
    Zone(55, inf, "Unhealthy", "critical"),
)
HUMIDITY_ZONES = (
    Zone(0, 30, "Too dry", "warning"),
    Zone(30, 60, "Comfortable", "good"),
    Zone(60, inf, "Damp", "warning"),
)
SMOKE_PREALARM = 1.5  # % obs/m
SMOKE_ALARM = 4.0     # % obs/m
SMOKE_ZONES = (
    Zone(0, SMOKE_PREALARM, "Clear", "good"),
    Zone(SMOKE_PREALARM, SMOKE_ALARM, "Pre-alarm", "warning"),
    Zone(SMOKE_ALARM, inf, "Alarm", "critical"),
)
# Classic aneroid barometer dial words.
PRESSURE_ZONES = (
    Zone(-inf, 1000, "Rain", "info"),
    Zone(1000, 1016, "Change", "info"),
    Zone(1016, 1033, "Fair", "info"),
    Zone(1033, inf, "Very dry", "info"),
)
PRESSURE_FALLING_FAST = -3.0  # hPa in 3 hours
# Vapour-pressure deficit (kPa) comfort bands for living spaces.
VPD_ZONES = (
    Zone(-inf, 0.6, "Damp / mold risk", "info"),
    Zone(0.6, 0.8, "Slightly humid", "info"),
    Zone(0.8, 1.6, "Comfort zone", "good"),
    Zone(1.6, 2.0, "Slightly dry", "warning"),
    Zone(2.0, inf, "Too dry", "critical"),
)

ZONES: dict[str, tuple[Zone, ...]] = {
    "co2": CO2_ZONES,
    "pm25": PM25_ZONES,
    "humidity": HUMIDITY_ZONES,
    "smoke": SMOKE_ZONES,
    "pressure": PRESSURE_ZONES,
}


def zone_for(zones: tuple[Zone, ...], value: float) -> Zone:
    for zone in zones:
        if zone.low <= value < zone.high:
            return zone
    return zones[-1]

