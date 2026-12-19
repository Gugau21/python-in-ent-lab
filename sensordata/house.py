"""A small physical model of the flat, advanced one minute at a time.

Each room is a well-mixed box of air: office, bedroom and kitchen (with
sensors) plus "flat", the living room, hall and bathroom together (no sensors,
but air moves to and from it through open doors). Per minute we integrate:

* CO₂ (ppm):     people breathe it out; outdoor air and air from the flat dilute
                 it. Air changes per hour (ACH) jump when a window opens or the
                 cooker hood runs.
* temperature:   heat leaks outside and to the flat, radiators with a thermostat
                 (heating season only) add heat, the hob adds heat, an open
                 window cools the air (the walls keep most of their heat).
* humidity:      modelled as absolute humidity (g/m³), so heating cold winter air
                 dries the flat out, as in real life. Breathing and pots of boiling
                 water add moisture; walls and furniture buffer it.
* smoke:         kitchen only; frying makes a little, burning food a lot.

The numbers are tuned so the story day reproduces slides 9-11 of our
presentation; they are plausible, not measured.
"""
from dataclasses import dataclass

from .physics import absolute_humidity, bump
from .routine import FLAT, PEOPLE, DayPlan
from .weather import Outdoor

DT_H = 1.0 / 60.0  # one minute, in hours

# Per person, by activity: CO₂ litres/h, water g/h, heat °C/h in a 30 m³ room.
CO2_L_PER_H = {"sleep": 13.0, "rest": 18.0, "active": 24.0}
WATER_G_PER_H = {"sleep": 35.0, "rest": 45.0, "active": 60.0}
HEAT_C_PER_H = {"sleep": 0.12, "rest": 0.2, "active": 0.3}

WINDOW_ACH = 9.0          # fully open window (tilted = 0.2 of that)
HOOD_ACH = 5.0
HOOD_CAPTURE = 0.75       # share of steam and smoke the hood takes away at the source
DOOR_OPEN_ACH = 1.5       # air exchanged with the flat through an open door
DOOR_SHUT_ACH = 0.1
LEAK_HEAT = 0.06          # 1/h, through walls and glazing
WALL_HEAT_TO_FLAT = 0.12  # 1/h, through inner walls
WINDOW_HEAT_SHARE = 0.08  # an open window cools the air, not the walls
RADIATOR_C_PER_H = 2.4
HYSTERESIS = 0.2
BUFFER_RATE = 0.25        # 1/h, walls exchange moisture towards BUFFER_RH
BUFFER_RH = 34.0
HOB_C_PER_H = 2.0
HOB_WATER_G_PER_H = 150.0
BOIL_WATER_G_PER_H = 420.0
FRY_WATER_G_PER_H = 80.0
SMOKE_FRYING = 0.6        # % obs/m per hour
SMOKE_COOKING = 0.1
SMOKE_BURNING = 80.0
SMOKE_DEPOSITION = 0.5    # 1/h, smoke settles on surfaces


@dataclass(frozen=True)
class RoomAir:
    volume_m3: float
    leak_ach: float


ROOM_AIR = {
    "office": RoomAir(32.0, 0.42),
    "bedroom": RoomAir(32.0, 0.40),
    "kitchen": RoomAir(25.0, 0.5),
    FLAT: RoomAir(70.0, 0.4),
}


@dataclass
class Box:
    temperature: float
    abs_humidity: float
    co2: float
    smoke: float = 0.0
    heating: bool = False


def setpoint(room: str, minute: int, plan: DayPlan) -> float:
    hour = minute / 60
    boost = plan.heating_boost.get(room, 0.0) if 8.0 <= hour < 23.0 else 0.0  # daytime only
    if room == "bedroom":
        return (18.5 if hour < 6.5 or hour >= 22.0 else 20.0) + boost
    if room == "office":
        working = 7.5 <= hour < 18.5 if plan.kind != "weekend" else 9.0 <= hour < 22.0
        return (21.5 if working else 19.0) + boost
    return (20.5 if room == "kitchen" else 21.0) + boost


class House:
    def __init__(self, outdoor: Outdoor):
        self.boxes = {
            room: Box(20.5, absolute_humidity(20.5, 40.0), outdoor.co2 + 100)
            for room in ROOM_AIR
        }

    def step(self, plan: DayPlan, minute: int, out: Outdoor, heating_season: bool) -> None:
        """Advance every room by one minute."""
        flat = self.boxes[FLAT]
        out_abs = absolute_humidity(out.temperature, out.humidity)
        hour = minute / 60
        sun = 0.35 * max(0.0, bump(hour, 13.5, 3.5)) if not heating_season else 0.0

        # Sources in each box this minute.
        co2 = dict.fromkeys(ROOM_AIR, 0.0)    # ppm/h
        water = dict.fromkeys(ROOM_AIR, 0.0)  # g/m³/h
        heat = dict.fromkeys(ROOM_AIR, sun)   # °C/h
        for person in PEOPLE:
            room = plan.where[person][minute]
            if room is None:
                continue
            activity = plan.activity[person][minute]
            volume = ROOM_AIR[room].volume_m3
            co2[room] += CO2_L_PER_H[activity] * 1000 / volume
            water[room] += WATER_G_PER_H[activity] / volume
            heat[room] += HEAT_C_PER_H[activity] * 30 / volume

        hood = plan.hood[minute]
        escape = 1 - HOOD_CAPTURE if hood else 1.0
        power = plan.cooking[minute]
        kitchen_volume = ROOM_AIR["kitchen"].volume_m3
        water["kitchen"] += escape * (
            HOB_WATER_G_PER_H * power
            + BOIL_WATER_G_PER_H * plan.boiling[minute]
            + FRY_WATER_G_PER_H * plan.frying[minute]
        ) / kitchen_volume
        heat["kitchen"] += HOB_C_PER_H * power
        smoke_source = escape * (
            SMOKE_FRYING * plan.frying[minute]
            + SMOKE_COOKING * power
            + SMOKE_BURNING * plan.burning[minute]
        )

        # Exchange with the flat (m³/h), counted from both sides.
        to_flat = {}
        for room in ("office", "bedroom", "kitchen"):
            door_open = plan.door_open[room][minute] if room in plan.door_open else True
            to_flat[room] = (DOOR_OPEN_ACH if door_open else DOOR_SHUT_ACH) * ROOM_AIR[room].volume_m3

        flat_volume = ROOM_AIR[FLAT].volume_m3
        updates = {}
        for room, box in self.boxes.items():
            air = ROOM_AIR[room]
            window = plan.window.get(room, [0.0])[minute] if room != FLAT else 0.0
            ach_out = air.leak_ach + WINDOW_ACH * window + (HOOD_ACH if room == "kitchen" and hood else 0.0)
            if room == FLAT:
                mixes = [(to_flat[r] / flat_volume, self.boxes[r]) for r in to_flat]
            else:
                mixes = [(to_flat[room] / air.volume_m3, flat)]

            # Thermostat with hysteresis: the familiar radiator saw-tooth.
            target = setpoint(room, minute, plan)
            if not heating_season:
                box.heating = False
            elif box.temperature < target - HYSTERESIS:
                box.heating = True
            elif box.temperature > target + HYSTERESIS:
                box.heating = False

            d_co2 = co2[room] - ach_out * (box.co2 - out.co2)
            d_abs = (
                water[room]
                - ach_out * (box.abs_humidity - out_abs)
                - BUFFER_RATE * (box.abs_humidity - absolute_humidity(box.temperature, BUFFER_RH))
            )
            d_temp = (
                LEAK_HEAT * (out.temperature - box.temperature)
                + WINDOW_HEAT_SHARE * (ach_out - air.leak_ach) * (out.temperature - box.temperature)
                + (RADIATOR_C_PER_H if box.heating else 0.0)
                + heat[room]
            )
            for rate, other in mixes:
                d_co2 -= rate * (box.co2 - other.co2)
                d_abs -= rate * (box.abs_humidity - other.abs_humidity)
                d_temp -= (0.15 * rate + WALL_HEAT_TO_FLAT / len(mixes)) * (box.temperature - other.temperature)
            d_smoke = 0.0
            if room == "kitchen":
                d_smoke = smoke_source - (ach_out + mixes[0][0] + SMOKE_DEPOSITION) * box.smoke
            updates[room] = (d_co2, d_abs, d_temp, d_smoke)

        for room, (d_co2, d_abs, d_temp, d_smoke) in updates.items():
            box = self.boxes[room]
            box.co2 = max(out.co2, box.co2 + d_co2 * DT_H)
            box.abs_humidity = max(0.5, box.abs_humidity + d_abs * DT_H)
            box.temperature += d_temp * DT_H
            box.smoke = max(0.0, box.smoke + d_smoke * DT_H)
