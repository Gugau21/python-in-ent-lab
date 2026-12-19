"""Outdoor weather on the balcony: temperature, humidity, pressure and PM2.5.

The climate is roughly southern Poland: frosty, damp winters with smog in the
evening when people heat their homes; mild, cleaner summers. On top of the
monthly normals:

* each day has its own temperature anomaly and smog level (they persist for a
  few days, as weather does);
* weather fronts pass at random: pressure falls by 6-18 hPa, the air gets damp
  and cooler, and the wind behind the front cleans the smog away;
* the story day (slide 8) has smog reaching 92 µg/m³ at 20:00 and a front
  arriving, so the pressure is about 1003 hPa and falling quickly at 20:00.

Weather is a pure function of time once the per-day values are drawn, so it is
the same however fast or slow the stream is consumed.
"""
import random
from dataclasses import dataclass
from datetime import date, timedelta
from math import exp, log, pi, sin

from .physics import bump, hour_bump
from .routine import DAY, Event, hm

# Monthly normals:  mean °C, daily swing °C, mean RH %, typical PM2.5 µg/m³
CLIMATE = {
    1: (-2.0, 2.5, 86, 32), 2: (-0.5, 3.0, 82, 28), 3: (3.5, 4.0, 76, 20),
    4: (9.0, 5.0, 70, 13), 5: (14.0, 5.5, 70, 10), 6: (17.5, 5.5, 72, 9),
    7: (19.5, 5.5, 72, 9), 8: (19.0, 5.5, 74, 9), 9: (14.5, 5.0, 78, 11),
    10: (9.0, 4.0, 82, 18), 11: (4.0, 3.0, 86, 26), 12: (0.0, 2.5, 87, 32),
}
HEATING_MONTHS = {1, 2, 3, 4, 10, 11, 12}

FRONT_FALL_H = 6.0     # pressure falls over ~6 h before the front ...
FRONT_RISE_H = 14.0    # ... and recovers more slowly after it
STORY_FRONT = hm("22:30")
STORY_FRONT_DEPTH = 12.0
STORY_PRESSURE_AT_20 = 1003.0
STORY_PM25_AT_20 = 92.0


@dataclass(frozen=True)
class Outdoor:
    temperature: float
    humidity: float
    pressure: float
    pm25: float
    co2: float  # not measured (the balcony has no CO₂ sensor), but rooms breathe it


@dataclass(frozen=True)
class Front:
    centre: int   # minute index of the lowest pressure
    depth: float  # hPa


@dataclass
class DayWeather:
    temp_anomaly: float
    smog_z: float
    fronts: list[Front]


class Weather:
    def __init__(self, seed: int, origin: date, story_days: frozenset[date] = frozenset()):
        self.seed = seed
        self.origin = origin  # minute index 0 = local midnight of this date
        self.story_days = story_days
        rng = random.Random(f"{seed}:weather")
        self.phase = [rng.uniform(0, 2 * pi) for _ in range(3)]
        self._days: dict[int, DayWeather] = {}
        self._first = -3
        self._story_offset: dict[int, float] = {}

    # ----------------------------------------------------------- per day
    def day(self, d: int) -> DayWeather:
        while self._first + len(self._days) <= d:
            self._draw(self._first + len(self._days))
        return self._days[d]

    def _draw(self, d: int) -> None:
        day = self.origin + timedelta(days=d)
        rng = random.Random(f"{self.seed}:weather:{day.isoformat()}")
        prev = self._days.get(d - 1)
        anomaly = (0.7 * prev.temp_anomaly if prev else 0.0) + rng.gauss(0, 1.8)
        smog = (0.65 * prev.smog_z if prev else 0.0) + rng.gauss(0, 0.45)
        if prev and prev.fronts:
            smog -= 0.8  # the wind behind yesterday's front cleaned the air
        story_near = any(day + timedelta(days=k) in self.story_days for k in (-1, 0, 1))
        fronts = []
        if day in self.story_days:
            fronts.append(Front(d * DAY + STORY_FRONT, STORY_FRONT_DEPTH))
            smog = max(smog, 0.3)
        elif not story_near and rng.random() < 0.2:
            fronts.append(Front(d * DAY + rng.randint(0, DAY - 1), rng.uniform(6, 18)))
        self._days[d] = DayWeather(anomaly, smog, fronts)
        if day in self.story_days:
            self._fix_story(d)

    def _fix_story(self, d: int) -> None:
        """Shift the story day's pressure so it reads 1003 hPa at 20:00 (slide 6).

        The front itself has a fixed depth, so the fall before 20:00 is quick; a
        broad offset (a day and a half wide) moves the whole curve to the slide's value.
        """
        at20 = d * DAY + hm("20:00")
        self.day(d + 1)  # the pressure near 20:00 also looks at tomorrow's fronts
        self._story_offset[d] = 0.0
        self._story_offset[d] = STORY_PRESSURE_AT_20 - self._pressure(at20)

    # ------------------------------------------------------------ at time
    def _interp(self, minute: int, attr: str) -> float:
        """Daily value, smoothly interpolated between the noons of two days."""
        x = (minute - DAY // 2) / DAY
        d0 = int(x // 1)
        w = x - d0
        return (1 - w) * getattr(self.day(d0), attr) + w * getattr(self.day(d0 + 1), attr)

    def _fronts_near(self, minute: int) -> list[Front]:
        d = minute // DAY
        return [f for k in (-2, -1, 0, 1) for f in self.day(d + k).fronts]

    def _pressure(self, minute: int) -> float:
        hours = minute / 60
        p = self.phase
        value = (
            1015.0
            + 6.0 * sin(2 * pi * hours / (24 * 5.3) + p[0])
            + 3.0 * sin(2 * pi * hours / (24 * 2.1) + p[1])
            + 0.5 * sin(2 * pi * hours / 12)  # atmospheric tide
        )
        for front in self._fronts_near(minute):
            width = FRONT_FALL_H if minute < front.centre else FRONT_RISE_H
            value -= front.depth * exp(-(((minute - front.centre) / 60 / width) ** 2))
        for d, offset in self._story_offset.items():
            value += offset * bump(minute, d * DAY + hm("20:00"), 36 * 60)
        return value

    def _front_wetness(self, minute: int) -> float:
        """0..1: rain and cloud around a front."""
        return max((bump(minute, f.centre, 5 * 60) for f in self._fronts_near(minute)), default=0.0)

    def _front_cleaning(self, minute: int) -> float:
        """0..1: how much of the smog the wind behind a front has blown away."""
        return max((bump(minute, f.centre + 10 * 60, 10 * 60) for f in self._fronts_near(minute)),
                   default=0.0)

    def _pm25_raw(self, minute: int) -> float:
        day = self.origin + timedelta(days=minute // DAY)
        h = (minute % DAY) / 60
        typical = CLIMATE[day.month][3]
        level = exp(log(typical) + self._interp(minute, "smog_z"))
        heating = 1.0 if day.month in HEATING_MONTHS else 0.15
        shape = (
            0.55
            + 0.35 * hour_bump(h, 8.0, 1.5)  # morning traffic
            + heating * 1.3 * hour_bump(h, 22.0, 3.5)  # evening: stoves and boilers
        )
        return 3.0 + level * shape * (1 - 0.7 * self._front_cleaning(minute))

    def _story_boost(self, minute: int) -> float:
        d = minute // DAY
        boost = 1.0
        for dd in (d, d - 1):  # the story evening's smog lasts past midnight
            if self.origin + timedelta(days=dd) not in self.story_days:
                continue
            centre = dd * DAY + hm("22:00")
            at20 = dd * DAY + hm("20:00")
            b20 = bump(at20, centre, 5 * 60)
            k_needed = 1 + (STORY_PM25_AT_20 / self._pm25_raw(at20) - 1) / b20
            boost *= 1 + (k_needed - 1) * bump(minute, centre, 5 * 60)
        return boost

    def at(self, minute: int) -> Outdoor:
        """Outdoor air at `minute` (minutes since local midnight of `origin`)."""
        day = self.origin + timedelta(days=minute // DAY)
        h = (minute % DAY) / 60
        mean, swing, rh_mean, _ = CLIMATE[day.month]
        daily = sin(2 * pi * (h - 9) / 24)  # warmest ~15:00, coldest ~03:00
        wet = self._front_wetness(minute)
        temperature = mean + self._interp(minute, "temp_anomaly") + swing * daily - 1.5 * wet
        humidity = min(99.0, max(30.0, rh_mean - 10 * daily + 10 * wet))
        pm25 = self._pm25_raw(minute) * self._story_boost(minute)
        co2 = 425 + 12 * hour_bump(h, 5.0, 3.0)
        return Outdoor(temperature, humidity, self._pressure(minute), pm25, co2)

    def heating_season(self, minute: int) -> bool:
        day = self.origin + timedelta(days=minute // DAY)
        return CLIMATE[day.month][0] + self._interp(minute, "temp_anomaly") < 13.0

    def events(self, d: int) -> list[Event]:
        """Labelled weather moments that happen on day `d` (minute of that day)."""
        found = []
        for k in (0, 1):
            for front in self.day(d + k).fronts:
                warn = front.centre - 6 * 60
                for minute, label, kind in (
                    (warn, "Pressure falling: front arriving", "front"),
                    (front.centre, "Front passing", "front"),
                ):
                    if d * DAY <= minute < (d + 1) * DAY:
                        found.append(Event(minute - d * DAY, "balcony", kind, label))
        if self.origin + timedelta(days=d) in self.story_days:
            found.append(Event(hm("16:00"), "balcony", "smog", "Smog building up"))
        return sorted(found, key=lambda e: e.minute)
