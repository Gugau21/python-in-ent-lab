"""A small, deterministic physical model of the flat.

Each room is a well-mixed box of air. Every simulated minute we integrate:

* CO₂ (ppm):      people (and the gas stove) add CO₂, ventilation pulls the room
                  towards the outdoor level. Air changes per hour (ACH) jump when
                  a window opens or the cooker hood runs.
* temperature:    heat leaks to outside and to the rest of the flat, a radiator
                  with a thermostat (hysteresis) adds heat, the stove adds heat,
                  an open window cools the air (damped by the walls' heat).
* humidity:       modelled as absolute humidity (g/m³) so that heating dry
                  winter air lowers relative humidity, as it does in reality.
                  Breathing and boiling add water; walls buffer it.
* smoke density:  only in the kitchen; a burning pan is a strong source.

Outdoor weather (balcony) is a deterministic function of time and the seed:
daily temperature cycle, slow pressure systems, an optional storm front with
rain, and PM2.5 from traffic and evening wood heating.

The random generator is seeded once and called in a fixed order, so the same
arguments always produce the same readings, however fast the run is paced.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import exp, pi, sin

import numpy as np

from .catalog import METRICS, ROOMS
from .psychro import absolute_humidity, relative_humidity
from .scenarios import ACTIVITY_TEXT, Conditions, DayPlan, Scenario

DT_H = 1.0 / 60.0  # one simulated minute, in hours

# CO₂ exhaled per person, litres per hour, by activity.
CO2_L_PER_H = {"sleep": 13.0, "rest": 19.0, "active": 26.0}
# Water vapour per person, grams per hour.
WATER_G_PER_H = {"sleep": 30.0, "rest": 45.0, "active": 65.0}
HEAT_C_PER_H = {"sleep": 0.15, "rest": 0.25, "active": 0.35}

BASE_ACH = 0.35          # closed windows, normal leakage
WINDOW_ACH = 6.0         # fully open window
HOOD_ACH = 4.0
LEAK_TO_OUTSIDE = 0.06   # 1/h, through walls and glazing
COUPLING_TO_FLAT = 0.25  # 1/h, towards the unmonitored rooms at FLAT_TEMP
FLAT_TEMP = 20.5
WINDOW_HEAT_SHARE = 0.12  # walls and furniture keep most of the heat
RADIATOR_C_PER_H = 2.6
HYSTERESIS = 0.2
BUFFER_RATE = 0.3        # 1/h, walls exchange moisture towards 45 % RH
STOVE_C_PER_H = 2.4
STOVE_WATER_G_PER_H = 260.0
STOVE_CO2_PPM_PER_H = 1500.0  # gas hob
HOOD_CAPTURE = 0.7
SMOKE_COOKING = 0.4      # % obs/m per hour
SMOKE_BURNING = 55.0
SMOKE_DEPOSITION = 0.6   # 1/h

# Sensor noise: AR(1) drift plus quantisation to the sensor's resolution.
NOISE = {
    "temperature": (0.03, 0.01),
    "humidity": (0.25, 0.1),
    "co2": (5.0, 1.0),
    "smoke": (0.006, 0.01),
    "pressure": (0.05, 0.1),
    "pm25": (0.7, 0.1),
}


def setpoint(room: str, minute: int) -> float:
    hour = minute / 60
    if room == "bedroom":
        return 18.5 if hour < 6.5 or hour >= 22.5 else 20.0
    if room == "office":
        return 21.0 if 7.5 <= hour < 18.5 else 19.0
    return 20.5


def bump(x: float, centre: float, width: float) -> float:
    return exp(-(((x - centre) / width) ** 2))


@dataclass
class Outdoor:
    temperature: float
    humidity: float
    co2: float
    pressure: float
    pm25: float
    storm: float  # 0..1, how strong the front is right now


class Weather:
    def __init__(self, seed: int, storm_days: set[int]):
        rng = np.random.default_rng(seed + 7919)
        self.phase = rng.uniform(0, 2 * pi, size=4)
        self.storm_days = storm_days

    def storm_level(self, hours: float) -> float:
        level = 0.0
        for day in self.storm_days:
            centre = day * 24 + 19.0  # deepest at 19:00 of that day
            width = 5.0 if hours < centre else 9.0  # falls fast, recovers slowly
            level = max(level, bump(hours, centre, width))
        return level

    def at(self, hours: float) -> Outdoor:
        """`hours` counts from midnight of the first live day."""
        p = self.phase
        hour_of_day = hours % 24
        day = hours / 24
        storm = self.storm_level(hours)
        daily = sin(2 * pi * (hour_of_day - 9) / 24)  # max ~15:00, min ~03:00
        mean = 1.5 + 2.0 * sin(day * 1.3 + p[0])
        temperature = mean + 2.8 * daily - 1.8 * storm
        humidity = min(98.0, max(55.0, 86 - 11 * daily + 12 * storm))
        pressure = (
            1014
            + 9 * sin(2 * pi * hours / (24 * 4.5) + p[1])
            + 4 * sin(2 * pi * hours / (24 * 1.8) + p[2])
            + 0.6 * sin(2 * pi * hours / 12)  # atmospheric tide
            - 17 * storm
        )
        pm25 = (
            7
            + 7 * bump(hour_of_day, 8.0, 1.2)
            + 5 * bump(hour_of_day, 18.0, 1.5)
            + 20 * bump(hour_of_day, 20.5, 2.2) * (1 + 0.4 * sin(day * 2.1 + p[3]))
        ) * (1 - 0.7 * storm)
        co2 = 420 + 8 * bump(hour_of_day, 4.0, 3.0)
        return Outdoor(temperature, humidity, co2, pressure, pm25, storm)


@dataclass
class Box:
    """Air state of one indoor room."""

    temperature: float
    abs_humidity: float
    co2: float
    smoke: float = 0.0
    heating: bool = False


class House:
    def __init__(self, scenario: Scenario, day0: datetime, seed: int, first_day: int):
        self.scenario = scenario
        self.day0 = day0  # midnight of the first live day (timezone-aware)
        self.rng = np.random.default_rng(seed)
        storm_days = {d for d in range(first_day, first_day + 400) if scenario.plan_for(d).storm}
        self.weather = Weather(seed, storm_days)
        start = self.weather.at(first_day * 24)
        self.boxes = {
            key: Box(
                temperature=setpoint(key, 0),
                abs_humidity=absolute_humidity(setpoint(key, 0), 45.0),
                co2=start.co2 + 80,
            )
            for key, room in ROOMS.items()
            if not room.outdoor
        }
        self.noise = {(r, m): 0.0 for r, room in ROOMS.items() for m in room.metrics}
        self.last_conditions = Conditions()
        self.last_outdoor = start

    # ----------------------------------------------------------------- physics
    def _step_room(self, key: str, box: Box, now: Conditions, out: Outdoor, minute: int):
        room = ROOMS[key]
        volume = room.volume_m3
        opening = now.windows.get(key, 0.0)
        hood = key == "kitchen" and now.hood
        ach = BASE_ACH + WINDOW_ACH * opening + (HOOD_ACH if hood else 0.0)

        here = now.where == key
        activity = now.activity if here else None
        co2_gain = CO2_L_PER_H[activity] * 1000 / volume if activity else 0.0
        water_gain = WATER_G_PER_H[activity] / volume if activity else 0.0
        heat_gain = HEAT_C_PER_H[activity] if activity else 0.0
        smoke_gain = 0.0
        if key == "kitchen" and now.cooking:
            capture = 1 - HOOD_CAPTURE if hood else 1.0
            co2_gain += STOVE_CO2_PPM_PER_H * now.cooking * capture * 25 / volume
            water_gain += STOVE_WATER_G_PER_H * now.cooking * capture / volume
            heat_gain += STOVE_C_PER_H * now.cooking
            smoke_gain += SMOKE_COOKING * now.cooking
        if key == "kitchen" and now.burning:
            smoke_gain += SMOKE_BURNING
            heat_gain += 1.0

        # Thermostat with hysteresis gives the familiar radiator saw-tooth.
        target = setpoint(key, minute)
        if box.temperature < target - HYSTERESIS:
            box.heating = True
        elif box.temperature > target + HYSTERESIS:
            box.heating = False

        d_temp = (
            LEAK_TO_OUTSIDE * (out.temperature - box.temperature)
            + COUPLING_TO_FLAT * (FLAT_TEMP - box.temperature)
            + WINDOW_HEAT_SHARE * (ach - BASE_ACH) * (out.temperature - box.temperature)
            + (RADIATOR_C_PER_H if box.heating else 0.0)
            + heat_gain
        )
        out_abs = absolute_humidity(out.temperature, out.humidity)
        wall_abs = absolute_humidity(box.temperature, 45.0)
        d_abs = (
            water_gain
            - ach * (box.abs_humidity - out_abs)
            - BUFFER_RATE * (box.abs_humidity - wall_abs)
        )
        d_co2 = co2_gain - ach * (box.co2 - out.co2)
        d_smoke = smoke_gain - (ach + SMOKE_DEPOSITION) * box.smoke

        box.temperature += d_temp * DT_H
        box.abs_humidity = max(0.5, box.abs_humidity + d_abs * DT_H)
        box.co2 += d_co2 * DT_H
        box.smoke = max(0.0, box.smoke + d_smoke * DT_H)

    def _sensor(self, room: str, metric: str, true_value: float) -> float:
        sigma, resolution = NOISE[metric]
        key = (room, metric)
        self.noise[key] = 0.9 * self.noise[key] + sigma * float(self.rng.standard_normal())
        value = true_value + self.noise[key]
        if metric in ("smoke", "pm25", "co2"):
            value = max(0.0, value)
        if metric == "humidity":
            value = min(100.0, value)
        return round(round(value / resolution) * resolution, METRICS[metric].decimals + 1)

    # ------------------------------------------------------------------- tick
    def plan(self, minute_index: int) -> tuple[DayPlan, int]:
        day, minute = divmod(minute_index, 1440)
        return self.scenario.plan_for(day), minute

    def step(self, minute_index: int) -> list[dict]:
        """Advance one minute (minute_index counts from day0 midnight); return readings."""
        plan, minute = self.plan(minute_index)
        now = plan.conditions(minute)
        out = self.weather.at(minute_index / 60)
        for key, box in self.boxes.items():
            self._step_room(key, box, now, out, minute)
        self.last_conditions, self.last_outdoor = now, out

        time = (self.day0 + timedelta(minutes=minute_index)).isoformat()
        records = []
        for key, room in ROOMS.items():
            if room.outdoor:
                truth = {
                    "temperature": out.temperature,
                    "humidity": out.humidity,
                    "co2": out.co2,
                    "pressure": out.pressure,
                    "pm25": out.pm25,
                }
            else:
                box = self.boxes[key]
                truth = {
                    "temperature": box.temperature,
                    "humidity": relative_humidity(box.temperature, box.abs_humidity),
                    "co2": box.co2,
                    "smoke": box.smoke,
                }
            for metric in room.metrics:
                records.append(
                    {
                        "time": time,
                        "room": key,
                        "sensor_id": room.sensor_id,
                        "metric": metric,
                        "value": self._sensor(key, metric, truth[metric]),
                        "unit": METRICS[metric].unit,
                    }
                )
        return records

    def events_between(self, first: int, last: int) -> list[dict]:
        """Labelled scenario events whose minute_index is in [first, last]."""
        found = []
        first_day, last_day = first // 1440, last // 1440
        for day in range(first_day, last_day + 1):
            for minute, room, label in self.scenario.plan_for(day).events():
                index = day * 1440 + minute
                if first <= index <= last:
                    found.append(
                        {
                            "time": (self.day0 + timedelta(minutes=index)).isoformat(),
                            "room": room,
                            "label": label,
                        }
                    )
            storm_centre = day * 1440 + 19 * 60
            if self.scenario.plan_for(day).storm and first <= storm_centre - 300 <= last:
                found.append(
                    {
                        "time": (self.day0 + timedelta(minutes=storm_centre - 300)).isoformat(),
                        "room": "balcony",
                        "label": "Storm front arriving",
                    }
                )
        return found

    def describe_now(self) -> dict:
        now, out = self.last_conditions, self.last_outdoor
        if now.where:
            doing = ACTIVITY_TEXT[now.activity].format(room=ROOMS[now.where].label.lower())
        else:
            doing = "elsewhere in the flat (no sensor)"
        notes = []
        for room, opening in sorted(now.windows.items()):
            notes.append(f"{ROOMS[room].label} window {'tilted' if opening < 0.5 else 'open'}")
        if now.cooking:
            notes.append("stove on")
        if now.burning:
            notes.append("something is burning!")
        if now.hood:
            notes.append("hood running")
        if out.storm > 0.3:
            notes.append("storm front overhead")
        return {
            "resident": doing,
            "where": now.where,
            "notes": notes,
            "windows": now.windows,
            "heating": {k: b.heating for k, b in self.boxes.items()},
        }
