"""What the flat contains: rooms, sensors, units and the zones that give a number meaning.

Everything here comes from our presentation (py-in-the-ent.pptx):

* 4 rooms, 6 sensor types, 14 data streams (slides 2-3);
* the zones behind every "status word" and chart band (slides 5-7, 12).

The generator, the loader and the dashboard should all import from this module,
so a unit or a threshold is written down exactly once.
"""
from dataclasses import dataclass
from math import inf


@dataclass(frozen=True)
class Metric:
    key: str           # name used in the data files
    label: str         # name shown to people
    unit: str          # unit written to the data files (ASCII, see DATA_CONTRACT.md)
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


@dataclass(frozen=True)
class Zone:
    """A band of values with one meaning: `low <= value < high`."""

    low: float
    high: float
    label: str   # status word for a tile, e.g. "Ventilate"
    level: str   # ok | warn | act | info  (warn = "needs attention", act = "act now")
    advice: str = ""  # what to do, empty when nothing needs doing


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


# --------------------------------------------------------------------- zones
# CO₂: German Environment Agency (UBA) indoor guide values (slide 7).
CO2_ZONES = (
    Zone(0, 1000, "Fine", "ok"),
    Zone(1000, 2000, "Ventilate", "warn", "Open window soon"),
    Zone(2000, inf, "Unacceptable", "act", "Open window now"),
)

# PM2.5: Polish air quality index (GIOŚ) bands, µg/m³ (slide 7).
PM25_ZONES = (
    Zone(0, 13, "Very good", "ok"),
    Zone(13, 35, "Good", "ok"),
    Zone(35, 55, "Moderate", "warn", "Sensitive people: limit time outside"),
    Zone(55, 75, "Sufficient", "warn", "Limit time outside"),
    Zone(75, 110, "Bad", "act", "Stay inside, keep windows shut"),
    Zone(110, inf, "Very bad", "act", "Stay inside, keep windows shut"),
)

# Smoke density, % obs/m. The alarm level is an example value; the real one comes
# from the detector's datasheet. Warning starts at half the alarm level (slide 7).
SMOKE_ALARM = 8.0
SMOKE_WARNING = SMOKE_ALARM / 2
SMOKE_ZONES = (
    Zone(0, SMOKE_WARNING, "Normal", "ok"),
    Zone(SMOKE_WARNING, SMOKE_ALARM, "Warning", "warn", "Open window; cooker hood on"),
    Zone(SMOKE_ALARM, inf, "Alarm", "act", "Check the kitchen now"),
)

# Indoor relative humidity, %.
HUMIDITY_ZONES = (
    Zone(0, 30, "Air too dry", "warn", "Humidifier or less heating"),
    Zone(30, 60, "Comfortable", "ok"),
    Zone(60, inf, "Too damp", "warn", "Ventilate; cooker hood on while cooking"),
)

# Indoor temperature, °C.
TEMPERATURE_ZONES = (
    Zone(-inf, 18, "Too cold", "warn", "Turn the heating up"),
    Zone(18, 25, "Comfortable", "ok"),
    Zone(25, inf, "Too warm", "warn", "Ventilate or turn the heating down"),
)

# Vapour-pressure deficit, kPa (slide 12): the corners of the 20-24 °C / 40-60 % box.
VPD_ZONES = (
    Zone(-inf, 0.9, "Too damp", "warn", "Ventilate; cooker hood on"),
    Zone(0.9, 1.8, "Comfortable", "ok"),
    Zone(1.8, inf, "Too dry", "warn", "Humidifier or less heating"),
)

# Pressure tendency: change over the last 3 hours, hPa (slides 5-6, barometer).
PRESSURE_FALLING_FAST = -3.0
PRESSURE_RISING_FAST = 3.0
PRESSURE_TENDENCY_ZONES = (
    Zone(-inf, PRESSURE_FALLING_FAST, "Falling quickly", "warn", "Rain likely"),
    Zone(PRESSURE_FALLING_FAST, -1.0, "Falling", "info"),
    Zone(-1.0, 1.0, "Steady", "info"),
    Zone(1.0, PRESSURE_RISING_FAST, "Rising", "info"),
    Zone(PRESSURE_RISING_FAST, inf, "Rising quickly", "info", "Clearing up"),
)

#: Zones per metric. Outdoor temperature and humidity have no "good" or "bad" band.
ZONES: dict[str, tuple[Zone, ...]] = {
    "co2": CO2_ZONES,
    "pm25": PM25_ZONES,
    "smoke": SMOKE_ZONES,
    "humidity": HUMIDITY_ZONES,
    "temperature": TEMPERATURE_ZONES,
    "vpd": VPD_ZONES,
}


def zone_for(metric: str, value: float, room: str | None = None) -> Zone | None:
    """The zone a reading falls in, or None when the metric has no zones there.

    >>> zone_for("co2", 1380).label
    'Ventilate'
    >>> zone_for("temperature", 3.1, room="balcony") is None
    True
    """
    if room is not None and ROOMS[room].outdoor and metric in ("temperature", "humidity"):
        return None
    zones = ZONES.get(metric)
    if zones is None:
        return None
    for zone in zones:
        if zone.low <= value < zone.high:
            return zone
    return zones[-1]


def pressure_tendency(change_3h_hpa: float) -> Zone:
    """Barometer word for the pressure change over the last 3 hours."""
    for zone in PRESSURE_TENDENCY_ZONES:
        if zone.low <= change_3h_hpa < zone.high:
            return zone
    return PRESSURE_TENDENCY_ZONES[-1]
