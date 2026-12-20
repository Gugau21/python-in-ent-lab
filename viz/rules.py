"""Thresholds, zones and comfort maths behind the graphics (slides 5-12).

Pure functions on plain numbers: no pandas, no files. The rest of viz/ asks
these functions whether a reading is fine, needs attention or needs action now.

    classify(1380, CO2_ZONES)            -> Zone("Ventilate", 1000, 2000, "attention", ...)
    status_for("pm25", 92)               -> Status("act", "Bad", "Stay inside")
    vpd_kpa(22.0, 28.0)                  -> 1.90

Sources of the zones (slide 7): PM2.5, the Polish air quality index (GIOŚ);
CO₂, the German Environment Agency (UBA) indoor guide values; smoke, half the
detector's alarm level and up (8.0 % obs/m is an example alarm level). The
indoor temperature band and the pressure-trend rule are not on the slides; they
are our own choices and live here so they are easy to change.
"""
import math
from collections.abc import Iterable
from dataclasses import dataclass

OK, ATTENTION, ACT = "ok", "attention", "act"
#: Levels from best to worst (slide 6: no label, "Needs attention", "Act now").
LEVELS: tuple[str, ...] = (OK, ATTENTION, ACT)

#: Colours from the slides for each level: tile accent bar, badge background, badge text.
LEVEL_COLORS: dict[str, dict[str, str]] = {
    OK: {"accent": "#2e8b57", "background": "#d5ecdf", "text": "#1d6b41"},
    ATTENTION: {"accent": "#c98a1b", "background": "#f8e3bd", "text": "#7a4a00"},
    ACT: {"accent": "#c0392b", "background": "#f5cbc8", "text": "#9b1c1c"},
}

# Band colours from slide 7.
_GREEN, _LIME, _YELLOW = "#cdeadb", "#e3f0cc", "#f6ebb5"
_ORANGE, _RED, _PURPLE, _BLUE = "#f7d8ad", "#f2c2bd", "#e3b9cd", "#d4e5f2"


def worst_level(levels: Iterable[str]) -> str:
    """The most urgent of `levels` ("ok" when there are none)."""
    return max(levels, key=LEVELS.index, default=OK)


@dataclass(frozen=True)
class Zone:
    """One band of a chart: values in [low, high) get this label and level."""
    label: str
    low: float    # inclusive; -inf for an open bottom band
    high: float   # exclusive; inf for an open top band
    level: str    # "ok" | "attention" | "act"
    color: str    # band colour from the slides, as a hex string
    advice: str = ""  # what to do, for a badge ("Open window soon")

    def contains(self, value: float) -> bool:
        return self.low <= value < self.high


@dataclass(frozen=True)
class Status:
    """What a tile or a room card says about one reading."""
    level: str        # "ok" | "attention" | "act"
    label: str        # "Comfortable", "Air too dry", "Bad", "Falling quickly"
    advice: str = ""  # "Stay inside", "Open window soon", "" when nothing to do


PM25_ZONES: tuple[Zone, ...] = (
    Zone("Very good", 0, 13, OK, _GREEN),
    Zone("Good", 13, 35, OK, _LIME),
    Zone("Moderate", 35, 55, ATTENTION, _YELLOW, "Limit long activity outside"),
    Zone("Sufficient", 55, 75, ATTENTION, _ORANGE, "Limit time outside"),
    Zone("Bad", 75, 110, ACT, _RED, "Stay inside"),
    Zone("Very bad", 110, math.inf, ACT, _PURPLE, "Stay inside, windows shut"),
)

CO2_ZONES: tuple[Zone, ...] = (
    Zone("Fine", 0, 1000, OK, _GREEN),
    Zone("Ventilate", 1000, 2000, ATTENTION, _YELLOW, "Open window soon"),
    Zone("Unacceptable", 2000, math.inf, ACT, _RED, "Open window now"),
)

#: The smoke detector's alarm level in % obs/m. An example value (slide 9); the
#: real one comes from the detector's datasheet.
SMOKE_ALARM = 8.0


def smoke_zones(alarm: float = SMOKE_ALARM) -> tuple[Zone, ...]:
    """Normal below half the alarm level, Warning up to it, Alarm from it."""
    return (
        Zone("Normal", 0, alarm / 2, OK, _GREEN),
        Zone("Warning", alarm / 2, alarm, ATTENTION, _YELLOW, "Open window; cooker hood on"),
        Zone("Alarm", alarm, math.inf, ACT, _RED, "Check the kitchen now"),
    )


#: Our choice (not on the slides): a comfortable indoor temperature band.
INDOOR_TEMPERATURE_ZONES: tuple[Zone, ...] = (
    Zone("Too cold", -math.inf, 18, ATTENTION, _BLUE, "Turn the heating up"),
    Zone("Comfortable", 18, 26, OK, _GREEN),
    Zone("Too warm", 26, math.inf, ATTENTION, _ORANGE, "Air the room or turn the heating down"),
)

#: VPD comfort bands in kPa (slide 12).
VPD_ZONES: tuple[Zone, ...] = (
    Zone("Too damp", 0, 0.9, ATTENTION, _BLUE, "Air the room; cooker hood on when cooking"),
    Zone("Comfortable", 0.9, 1.8, OK, _GREEN),
    Zone("Too dry", 1.8, math.inf, ATTENTION, _ORANGE, "Humidifier or less heating"),
)


@dataclass(frozen=True)
class Box:
    """A rectangle on the VPD chart: temperature in °C, relative humidity in %."""
    temperature_low: float
    temperature_high: float
    humidity_low: float
    humidity_high: float


#: The dashed comfort box on slide 12: 20-24 °C and 40-60 % humidity.
COMFORT_BOX = Box(20.0, 24.0, 40.0, 60.0)

#: Our choice (not on the slides): a pressure change this big in 3 hours is
#: "quick". Weather services call a fall of more than about 3 hPa in 3 h a
#: rapid fall, the sign that a front, and often rain, is coming.
PRESSURE_CHANGE_3H = 3.0

_HUMIDITY_LABELS = {"Too dry": "Air too dry", "Too damp": "Air too damp"}


def zones_for(metric: str, *, outdoor: bool = False, alarm: float = SMOKE_ALARM) -> tuple[Zone, ...]:
    """The bands drawn behind a chart of `metric`; () when the metric has none.

    Humidity has no fixed bands: whether air is too dry depends on the
    temperature too (see `status_for` and the VPD chart).
    """
    if metric == "pm25":
        return PM25_ZONES
    if metric == "co2":
        return CO2_ZONES
    if metric == "smoke":
        return smoke_zones(alarm)
    if metric == "temperature" and not outdoor:
        return INDOOR_TEMPERATURE_ZONES
    return ()


def classify(value: float, zones: tuple[Zone, ...]) -> Zone | None:
    """The zone `value` falls in. A value outside every band takes the nearest end band."""
    if not zones:
        return None
    for zone in zones:
        if zone.contains(value):
            return zone
    return zones[0] if value < zones[0].low else zones[-1]


def status_for(metric: str, value: float, *, outdoor: bool = False, change_3h: float | None = None,
               temperature: float | None = None, alarm: float = SMOKE_ALARM) -> Status | None:
    """The badge for one reading, or None for a stream that gets no badge.

    * pm25, co2, smoke, indoor temperature: the zone the value is in.
    * indoor humidity: from the VPD of (`temperature`, `value`), so the room
      plan agrees with the VPD chart ("Air too dry" above 1.8 kPa).
    * pressure: from `change_3h`, the change over the last 3 hours.
    * balcony temperature and humidity: None (an outdoor reference).
    """
    if metric == "pressure":
        if change_3h is None:
            return None
        if change_3h <= -PRESSURE_CHANGE_3H:
            return Status(ATTENTION, "Falling quickly", "Rain likely")
        if change_3h >= PRESSURE_CHANGE_3H:
            return Status(OK, "Rising quickly", "Clearing up")
        return Status(OK, "Steady")
    if metric == "humidity":
        if outdoor or temperature is None:
            return None
        zone = classify(vpd_kpa(temperature, value), VPD_ZONES)
        return Status(zone.level, _HUMIDITY_LABELS.get(zone.label, zone.label), zone.advice)
    zone = classify(value, zones_for(metric, outdoor=outdoor, alarm=alarm))
    return None if zone is None else Status(zone.level, zone.label, zone.advice)


#: Decimals shown on screen (slides 5-6), fewer than the files carry.
DISPLAY_DECIMALS: dict[str, int] = {
    "temperature": 1, "humidity": 0, "co2": 0, "smoke": 1, "pressure": 0, "pm25": 0,
}
#: Thousands separator of the slides ("1 380 ppm"): a narrow no-break space.
THOUSANDS = "\u202f"


def format_value(metric: str, value: float) -> str:
    """A reading as the slides print it: '22.6', '1 380', '0.3'."""
    decimals = DISPLAY_DECIMALS.get(metric, 1)
    rounded = round(value, decimals)
    if rounded == 0:
        rounded = 0.0  # no "-0.0"
    return f"{rounded:,.{decimals}f}".replace(",", THOUSANDS)


def saturation_vapour_pressure_kpa(temp_c: float) -> float:
    """Saturation vapour pressure of water over a flat surface (Tetens), in kPa."""
    return 0.6108 * math.exp(17.27 * temp_c / (temp_c + 237.3))


def vpd_kpa(temp_c: float, rh_percent: float) -> float:
    """Vapour-pressure deficit: how hard the air pulls moisture from skin and airways."""
    return saturation_vapour_pressure_kpa(temp_c) * (1.0 - rh_percent / 100.0)


def humidity_at_vpd(temp_c: float, kpa: float) -> float:
    """The relative humidity (%) at which air of `temp_c` has a VPD of `kpa`; the inverse of vpd_kpa.

    Can fall below 0 for a VPD the air cannot reach at that temperature.
    """
    return 100.0 * (1.0 - kpa / saturation_vapour_pressure_kpa(temp_c))
