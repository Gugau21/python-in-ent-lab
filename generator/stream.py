"""The sensors as an infinite stream, built from Python generators.

    simulate(start)  -> Tick, Tick, Tick, ...   one per simulated minute, forever

A Tick holds all 14 readings of one minute plus any labelled events (window
opened, food burning, front arriving). Everything else is a small function that
takes a stream and gives back a stream, so you compose them like a pipeline:

    ticks = simulate(start, seed=42)
    ticks = until(ticks, end)          # make it finite
    for record in records(ticks):      # flat record dictionaries (docs/ARCHITECTURE.md, part 2)
        ...

Nothing is computed until something asks for the next item, so a month of
data is never held in memory, and the same stream can run "live" forever
with `paced`.
"""
import itertools
import random
import time as wallclock
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .catalog import COLUMNS, METRICS, ROOMS, STREAMS
from .house import House
from .physics import relative_humidity
from .routine import DAY, Planner
from .weather import Outdoor, Weather

# Sensor noise: (slow drift sigma, white noise sigma). Values are then rounded
# to the metric's decimals, like a real sensor's resolution.
NOISE = {
    "temperature": (0.015, 0.02),
    "humidity": (0.12, 0.1),
    "co2": (3.0, 3.0),
    "smoke": (0.004, 0.01),
    "pressure": (0.02, 0.04),
    "pm25": (0.6, 1.2),
}
SMOKE_BASELINE = 0.06  # an optical smoke sensor never reads exactly zero


@dataclass(frozen=True)
class Event:
    time: datetime
    room: str
    kind: str   # window_open, window_close, cooking_start, burning, hood_on, wake, sleep, front, ...
    label: str  # short text for a chart annotation


@dataclass(frozen=True)
class Tick:
    time: datetime
    values: dict[str, float]  # column ("office_co2", ...) -> reading
    events: tuple[Event, ...] = ()


class Sensors:
    """Adds slowly drifting noise and rounding to the true values."""

    def __init__(self, seed: int):
        self.rng = random.Random(f"{seed}:sensors")
        self.drift = dict.fromkeys(COLUMNS, 0.0)

    def read(self, column: str, metric: str, true_value: float) -> float:
        slow, white = NOISE[metric]
        self.drift[column] = 0.95 * self.drift[column] + slow * self.rng.gauss(0, 1)
        value = true_value + self.drift[column] + white * self.rng.gauss(0, 1)
        if metric in ("co2", "smoke", "pm25"):
            value = max(0.0, value)
        if metric == "humidity":
            value = min(100.0, max(0.0, value))
        return round(value, METRICS[metric].decimals)


def _truth(house: House, out: Outdoor) -> dict[str, float]:
    values = {}
    for room, metric in STREAMS:
        if ROOMS[room].outdoor:
            value = getattr(out, metric)
        else:
            box = house.boxes[room]
            value = {
                "temperature": box.temperature,
                "humidity": relative_humidity(box.temperature, box.abs_humidity),
                "co2": box.co2,
                "smoke": box.smoke + SMOKE_BASELINE,
            }[metric]
        values[f"{room}_{metric}"] = value
    return values


def simulate(start: datetime, seed: int = 42, story_days: Iterable[date] = (),
             warmup_hours: float = 24.0) -> Iterator[Tick]:
    """Infinite generator of one Tick per minute, starting at `start`.

    `start` must be timezone-aware. The flat is simulated silently for
    `warmup_hours` first, so the first tick already looks lived-in. The same
    arguments always give the same ticks.
    """
    if start.tzinfo is None:
        raise ValueError("start must be timezone-aware, e.g. 2026-12-18T00:00+01:00")
    start = start.replace(second=0, microsecond=0)
    story = frozenset(story_days)
    origin = (start - timedelta(hours=warmup_hours)).date()
    origin_time = datetime(origin.year, origin.month, origin.day, tzinfo=start.tzinfo)
    first = int((start - origin_time).total_seconds() // 60)

    weather = Weather(seed, origin, story)
    planner = Planner(seed, story, is_warm=lambda day: day.month in (5, 6, 7, 8, 9))
    house = House(weather.at(0))
    sensors = Sensors(seed)
    events_today: dict[int, list] = {}
    events_day = -1

    for i in itertools.count():
        d, minute = divmod(i, DAY)
        plan = planner.plan(origin + timedelta(days=d))
        out = weather.at(i)
        house.step(plan, minute, out, weather.heating_season(i))
        if i < first:
            continue
        if d != events_day:
            events_today, events_day = {}, d
            for e in [*plan.events, *weather.events(d)]:
                events_today.setdefault(e.minute, []).append(e)
        now = origin_time + timedelta(minutes=i)
        values = {
            column: sensors.read(column, column.split("_", 1)[1], truth)
            for column, truth in _truth(house, out).items()
        }
        events = tuple(Event(now, e.room, e.kind, e.label) for e in events_today.get(minute, ()))
        yield Tick(now, values, events)


# --------------------------------------------------- stream -> stream helpers
def until(ticks: Iterable[Tick], end: datetime) -> Iterator[Tick]:
    """Ticks strictly before `end`: turns the infinite stream into a finite one."""
    return itertools.takewhile(lambda tick: tick.time < end, ticks)


def records(ticks: Iterable[Tick]) -> Iterator[dict]:
    """Flatten ticks into records (docs/ARCHITECTURE.md, part 2), one per sensor value."""
    for tick in ticks:
        stamp = tick.time.isoformat()
        for column, value in tick.values.items():
            room, metric = column.split("_", 1)
            yield {
                "time": stamp,
                "room": room,
                "sensor_id": ROOMS[room].sensor_id,
                "metric": metric,
                "value": value,
                "unit": METRICS[metric].unit,
            }


def events(ticks: Iterable[Tick]) -> Iterator[Event]:
    """Only the labelled moments of the stream."""
    return (event for tick in ticks for event in tick.events)


def paced(ticks: Iterable[Tick], live_from: datetime, speed: float = 1.0,
          sleep=wallclock.sleep, monotonic=wallclock.monotonic) -> Iterator[Tick]:
    """Pass ticks before `live_from` at once, then release them in real time.

    `speed` is simulated time per real time: 1 = real time, 60 = one simulated
    minute per real second.
    """
    wall_start = None
    for tick in ticks:
        if tick.time >= live_from:
            if wall_start is None:
                wall_start = monotonic()
            due = wall_start + (tick.time - live_from).total_seconds() / speed
            pause = due - monotonic()
            if pause > 0:
                sleep(pause)
        yield tick
