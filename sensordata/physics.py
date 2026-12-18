"""Small air-physics helpers: pure functions, no state."""
from math import exp


def saturation_vapour_pressure_kpa(temp_c: float) -> float:
    """Tetens formula, kPa."""
    return 0.6108 * exp(17.27 * temp_c / (temp_c + 237.3))


def vpd_kpa(temp_c: float, rh_percent: float) -> float:
    """Vapour-pressure deficit: how hard the air pulls moisture from skin and airways."""
    return saturation_vapour_pressure_kpa(temp_c) * (1.0 - rh_percent / 100.0)


def saturation_absolute_humidity(temp_c: float) -> float:
    """Grams of water vapour in one m³ of saturated air (Magnus formula)."""
    e_hpa = 6.112 * exp(17.62 * temp_c / (243.12 + temp_c))
    return 216.7 * e_hpa / (273.15 + temp_c)


def absolute_humidity(temp_c: float, rh_percent: float) -> float:
    return saturation_absolute_humidity(temp_c) * rh_percent / 100.0


def relative_humidity(temp_c: float, abs_g_m3: float) -> float:
    return min(100.0, max(0.0, 100.0 * abs_g_m3 / saturation_absolute_humidity(temp_c)))


def bump(x: float, centre: float, width: float) -> float:
    """Gaussian bump, 1 at `centre`."""
    return exp(-(((x - centre) / width) ** 2))


def hour_bump(hour: float, centre: float, width: float) -> float:
    """Like `bump`, for an hour of the day: 23:00 and 01:00 are two hours apart."""
    gap = abs(hour - centre) % 24
    return bump(min(gap, 24 - gap), 0.0, width)
