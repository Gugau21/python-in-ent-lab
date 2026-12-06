"""Stories for the flat: timed events drive the rooms, the rooms produce readings.

Each Scenario is deterministic for its seed, so the committed files in
scenario_data/ can be regenerated exactly with `uv run simulate.py --write-all`.
"""
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random

from home import Balcony, Bedroom, Kitchen, Office, Outdoor, Room

# Local clock of the flat. A fixed offset keeps the files independent of the
# computer's own timezone database.
LOCAL = timezone(timedelta(hours=3))


@dataclass(frozen=True)
class Event:
    """At a local clock time, change something in a room or outside.

    action: window (closed/ajar/open), people (int), cooking (bool), hood (bool),
    heating (target °C or None) or outdoor (dict of Outdoor fields; room "outdoor").
    """

    clock: str
    room: str
    action: str
    label: str
    value: object = True
    show: bool = True  # False for gradual weather steps that would clutter a chart


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    story: str
    start: datetime
    minutes: int
    make_rooms: Callable[[], list[Room]]
    outdoor: Callable[[], Outdoor]
    events: tuple[Event, ...]
    seed: int = 1

    def event_time(self, event: Event) -> datetime:
        """The first moment at or after the start whose clock matches the event."""
        hour, minute = map(int, event.clock.split(":"))
        moment = self.start.replace(hour=hour, minute=minute)
        return moment if moment >= self.start else moment + timedelta(days=1)

    def run(self) -> Iterator[list[dict]]:
        """Yield one minute of readings (every sensor of every room) at a time."""
        rng = random.Random(self.seed)
        rooms = {room.name: room for room in self.make_rooms()}
        outdoor = self.outdoor()
        due: dict[datetime, list[Event]] = {}
        for event in self.events:
            due.setdefault(self.event_time(event), []).append(event)

        for minute in range(self.minutes):
            instant = self.start + timedelta(minutes=minute)
            for event in due.get(instant, []):
                _apply(event, rooms, outdoor)
            readings = []
            for room in rooms.values():
                room.step(outdoor)
                readings.extend(room.readings(instant, rng))
            yield readings

    def events_payload(self) -> list[dict]:
        """Events worth marking on a chart, in time order, with UTC times."""
        marked = [e for e in self.events if e.show]
        marked.sort(key=self.event_time)
        return [{"time": self.event_time(e).astimezone(timezone.utc).isoformat(),
                 "room": e.room, "label": e.label} for e in marked]


def _apply(event: Event, rooms: dict[str, Room], outdoor: Outdoor) -> None:
    if event.action == "outdoor":
        assert isinstance(event.value, dict)
        for name, value in event.value.items():
            setattr(outdoor, name, value)
        return
    room = rooms[event.room]
    attribute = {"heating": "heating_target"}.get(event.action, event.action)
    setattr(room, attribute, event.value)


def load_events(csv_path: Path) -> list[dict]:
    """Events stored next to a readings file; none if the file is missing or broken."""
    path = Path(csv_path).with_suffix(".events.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _day(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute, tzinfo=LOCAL)


def _autumn() -> Outdoor:
    return Outdoor(temperature=8.0, humidity=80.0)


def _cold_night() -> Outdoor:
    return Outdoor(temperature=6.0, humidity=85.0)


def _bedroom_night(key: str, window: str) -> Scenario:
    ajar = window == "ajar"
    return Scenario(
        key=key,
        title="Bedroom night: window " + ("ajar" if ajar else "closed"),
        story=("Two people sleep from 22:30 to 07:00. "
               + ("The window stays ajar all night, so fresh air keeps CO2 in check."
                  if ajar else
                  "The window stays closed: within about an hour CO2 passes 1400 ppm and "
                  "keeps climbing all night — the night when you wake up tired.")),
        start=_day(5, 22, 0), minutes=9 * 60 + 30,
        make_rooms=lambda: [Bedroom(), Balcony()], outdoor=_cold_night,
        events=(*_ramp("22:00", 7 * 60, {"temperature": (6.0, 2.5)}),
                *_ramp("05:00", 150, {"temperature": (2.5, 4.0)}),
                Event("22:30", "bedroom", "people", "Go to bed", 2),
                Event("22:30", "bedroom", "window", "Window " + window, window),
                Event("07:00", "bedroom", "people", "Get up", 0)),
        seed=21)


def _kitchen(key: str, vent: bool) -> Scenario:
    events = [Event("17:30", "kitchen", "people", "Start cooking prep", 1),
              Event("18:00", "kitchen", "cooking", "Stove on", True),
              Event("19:00", "kitchen", "cooking", "Stove off", False),
              Event("19:30", "kitchen", "people", "Leave the kitchen", 0)]
    if vent:
        events += [Event("18:00", "kitchen", "window", "Window ajar, hood on", "ajar"),
                   Event("18:00", "kitchen", "hood", "Hood on", True, show=False),
                   Event("19:30", "kitchen", "window", "Window closed, hood off", "closed"),
                   Event("19:30", "kitchen", "hood", "Hood off", False, show=False)]
    return Scenario(
        key=key,
        title="Kitchen dinner: " + ("window ajar and hood on" if vent else "no ventilation"),
        story=("Dinner is cooked from 18:00 to 19:00. "
               + ("With the window ajar and the hood on, smoke and heat leave the room "
                  "as fast as the stove makes them." if vent else
                  "Nothing is ventilated: the kitchen gets hot, steamy and smoky, and the "
                  "smoke lingers long after the stove is off.")),
        start=_day(5, 17, 0), minutes=4 * 60,
        make_rooms=lambda: [Kitchen(), Balcony()], outdoor=_autumn,
        events=(*_ramp("17:00", 4 * 60, {"temperature": (8.0, 5.5)}), *events), seed=31)


def _ramp(start: str, minutes: int, changes: dict[str, tuple[float, float]]) -> tuple[Event, ...]:
    """Weather that changes gradually: hidden outdoor events every five minutes."""
    hour, minute = map(int, start.split(":"))
    steps = minutes // 5
    events = []
    for step in range(1, steps + 1):
        at = hour * 60 + minute + 5 * step
        values = {name: round(begin + (end - begin) * step / steps, 2)
                  for name, (begin, end) in changes.items()}
        events.append(Event(f"{at // 60 % 24:02d}:{at % 60:02d}", "outdoor", "outdoor",
                            "Weather changing", values, show=False))
    return tuple(events)


def _weather_front() -> Scenario:
    airing = [Event("19:00", room, "window", "Smoky dinner: windows open in the cold", "open",
                    show=room == "kitchen") for room in ("office", "bedroom", "kitchen")]
    closing = [Event("20:00", room, "window", "Windows closed", "closed",
                     show=room == "kitchen") for room in ("office", "bedroom", "kitchen")]
    return Scenario(
        key="weather_front",
        title="Weather front: the barometer warns first",
        story=("The balcony barometer drops 16 hPa between 08:00 and 16:00 — the warning. "
               "From 17:00 the front arrives: within an hour it is 2 °C outside and the air "
               "gets dusty (PM2.5 35 µg/m³). Dinner at 18:30 fills the kitchen with smoke, "
               "so at 19:00 the windows are opened for an hour in that weather: the smoke "
               "goes, but the whole flat drops to about 15 °C and the dust comes in."),
        start=_day(6, 6, 0), minutes=24 * 60,
        make_rooms=lambda: [Office(), Bedroom(), Kitchen(), Balcony()],
        outdoor=lambda: Outdoor(temperature=12.0, humidity=70.0, pressure=1018.0, pm25=8.0),
        events=(Event("08:00", "outdoor", "outdoor", "Pressure starts falling",
                      {"pressure": 1018.0}),
                *_ramp("08:00", 8 * 60, {"pressure": (1018.0, 1002.0)}),
                Event("09:00", "office", "people", "Start work", 1),
                Event("17:00", "outdoor", "outdoor", "Front arrives",
                      {"temperature": 12.0}),
                *_ramp("17:00", 60, {"temperature": (12.0, 2.0), "humidity": (70.0, 92.0),
                                     "pm25": (8.0, 35.0)}),
                Event("18:00", "office", "people", "Finish work", 0),
                Event("18:30", "kitchen", "cooking", "Dinner on the stove", True),
                Event("19:10", "kitchen", "cooking", "Stove off", False, show=False),
                *airing, *closing,
                Event("23:00", "bedroom", "people", "Go to bed", 2)),
        seed=41)


SCENARIOS: dict[str, Scenario] = {s.key: s for s in (
    Scenario(
        key="office_day",
        title="Office day: the window stays closed",
        story=("One person works from 09:00 in a small home office with the window "
               "closed. CO2 climbs steadily, passes 1400 ppm well before lunch — headache "
               "and poor focus — and keeps rising. "
               "At 15:00 the window is opened for 40 minutes and CO2 falls back to outdoor "
               "levels within half an hour, then starts climbing again."),
        start=_day(5, 8, 30), minutes=10 * 60,
        make_rooms=lambda: [Office(), Balcony()], outdoor=_autumn,
        events=(*_ramp("08:30", 330, {"temperature": (8.0, 13.0)}),
                *_ramp("14:00", 270, {"temperature": (13.0, 9.5)}),
                Event("09:00", "office", "people", "Arrive at work", 1),
                Event("15:00", "office", "window", "Window open", "open"),
                Event("15:40", "office", "window", "Window closed", "closed"),
                Event("18:00", "office", "people", "Go home", 0)),
        seed=11),
    _bedroom_night("bedroom_closed", "closed"),
    _bedroom_night("bedroom_ajar", "ajar"),
    _kitchen("kitchen_no_vent", vent=False),
    _kitchen("kitchen_vent", vent=True),
    _weather_front(),
)}

# Variants that tell one story by contrast; each pair shares its time span.
COMPARISONS: dict[str, tuple[str, str]] = {
    "bedroom": ("bedroom_closed", "bedroom_ajar"),
    "kitchen": ("kitchen_no_vent", "kitchen_vent"),
}
