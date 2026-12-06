"""A small flat as Python objects: rooms with sensors, stepped one minute at a time.

The physics is deliberately simple (first-order mixing): enough for the curves to
look and behave like a real room, not a building-simulation engine. Every room
reports readings in the standard record format from DATA_CONTRACT.md.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import random

from records import UNITS

# Air changes per hour for each window position; a kitchen hood adds to it.
AIR_CHANGES = {"closed": 0.5, "ajar": 2.0, "open": 6.0}
HOOD_AIR_CHANGES = 8.0
# One seated or sleeping adult breathes out about 0.3 litres of CO2 per minute.
CO2_LITRES_PER_PERSON_MINUTE = 0.3
HEATING_GAIN = 0.25  # how strongly a radiator pulls toward its target, per minute
COOKING_HEAT = 0.25  # degrees per minute from a stove in use
COOKING_SMOKE = 0.35  # % obs/m per minute while cooking
COOKING_STEAM = 0.15  # % relative humidity per minute while cooking
PERSON_HEAT = 0.004
PERSON_MOISTURE = 0.02

# Rounding and sensor noise (standard deviation) by metric.
DECIMALS = {"temperature": 2, "humidity": 1, "pressure": 1, "co2": 0, "smoke": 2, "pm25": 1}
NOISE = {"temperature": 0.03, "humidity": 0.1, "pressure": 0.05, "co2": 4.0, "smoke": 0.02,
         "pm25": 0.3}
NON_NEGATIVE = {"humidity", "co2", "smoke", "pm25"}


@dataclass(frozen=True)
class Sensor:
    """One physical quantity measured by one station in a room."""

    sensor_id: str
    metric: str

    @property
    def unit(self) -> str:
        return UNITS[self.metric]


@dataclass
class Outdoor:
    """Weather outside the flat; scenarios change it through events."""

    temperature: float
    humidity: float
    pressure: float = 1013.0
    pm25: float = 8.0
    co2: float = 420.0


class Room:
    """An indoor room: its state changes each minute and its sensors report it."""

    def __init__(self, name: str, volume_m3: float, sensors: tuple[Sensor, ...],
                 temperature: float, humidity: float, co2: float = 450.0,
                 heating_target: float | None = 21.5) -> None:
        self.name = name
        self.volume_m3 = volume_m3
        self.sensors = sensors
        self.temperature = temperature
        self.humidity = humidity
        self.co2 = co2
        self.smoke = 0.0
        self.pm25 = 5.0
        self.pressure = 1013.0
        self.window = "closed"
        self.people = 0
        self.cooking = False
        self.hood = False
        self.heating_target = heating_target

    def air_exchange(self) -> float:
        """Fraction of the room's air replaced with outdoor air in one minute."""
        return AIR_CHANGES[self.window] / 60.0

    def exhaust(self) -> float:
        """Fraction of air carrying smoke and steam away; a hood adds to the window.

        The hood's make-up air comes from the rest of the flat, so it removes smoke
        and steam without chilling the room the way an open window does.
        """
        return self.air_exchange() + (HOOD_AIR_CHANGES / 60.0 if self.hood else 0.0)

    def step(self, outdoor: Outdoor) -> None:
        """Advance the room by one minute."""
        k = self.air_exchange()
        litres = self.people * CO2_LITRES_PER_PERSON_MINUTE
        # Litres of CO2 in a room of V cubic metres: 1 L / (V * 1000 L) = 1000/V ppm.
        self.co2 += litres * 1000.0 / self.volume_m3 + k * (outdoor.co2 - self.co2)

        heat = k * (outdoor.temperature - self.temperature) + PERSON_HEAT * self.people
        if self.heating_target is not None:
            # A thermostat radiator only heats; it cannot cool a hot kitchen.
            heat += HEATING_GAIN * max(0.0, self.heating_target - self.temperature)
        if self.cooking:
            heat += COOKING_HEAT
        self.temperature += heat

        # Cold outdoor air holds little water; once warmed indoors it is drier.
        indoor_equivalent = 0.6 * outdoor.humidity
        self.humidity += (self.exhaust() * (indoor_equivalent - self.humidity)
                          + PERSON_MOISTURE * self.people)
        if self.cooking:
            self.humidity += COOKING_STEAM
        self.humidity = min(100.0, max(0.0, self.humidity))

        self.smoke = max(0.0, self.smoke + (COOKING_SMOKE if self.cooking else 0.0)
                         - self.exhaust() * self.smoke)
        self.pm25 += k * (outdoor.pm25 - self.pm25)
        self.pressure = outdoor.pressure

    def readings(self, instant: datetime, rng: random.Random) -> list[dict]:
        """One contract record per sensor, with a little measurement noise."""
        time = instant.astimezone(timezone.utc).isoformat()
        records = []
        for sensor in self.sensors:
            value = getattr(self, sensor.metric) + rng.gauss(0.0, NOISE[sensor.metric])
            if sensor.metric in NON_NEGATIVE:
                value = max(0.0, value)
            if sensor.metric == "humidity":
                value = min(100.0, value)
            records.append({"time": time, "room": self.name, "sensor_id": sensor.sensor_id,
                            "metric": sensor.metric,
                            "value": float(round(value, DECIMALS[sensor.metric])),
                            "unit": sensor.unit})
        return records


def _sensors(station: str, *metrics: str) -> tuple[Sensor, ...]:
    return tuple(Sensor(station, metric) for metric in metrics)


class Office(Room):
    def __init__(self) -> None:
        super().__init__("office", 20.0, _sensors("office-01", "temperature", "humidity", "co2"),
                         temperature=21.0, humidity=45.0)


class Bedroom(Room):
    def __init__(self) -> None:
        super().__init__("bedroom", 35.0,
                         _sensors("bedroom-01", "temperature", "humidity", "co2"),
                         temperature=20.5, humidity=48.0, heating_target=20.5)


class Kitchen(Room):
    def __init__(self) -> None:
        super().__init__("kitchen", 25.0,
                         _sensors("kitchen-01", "temperature", "humidity", "co2", "smoke"),
                         temperature=21.5, humidity=50.0)


class Balcony(Room):
    """An open balcony: it measures the outdoor air, so it simply follows it."""

    def __init__(self) -> None:
        super().__init__("balcony", 8.0,
                         _sensors("balcony-01", "temperature", "humidity", "co2", "pressure",
                                  "pm25"),
                         temperature=10.0, humidity=75.0, co2=420.0, heating_target=None)

    def step(self, outdoor: Outdoor) -> None:
        self.temperature = outdoor.temperature
        self.humidity = outdoor.humidity
        self.pressure = outdoor.pressure
        self.pm25 = outdoor.pm25
        self.co2 = outdoor.co2
