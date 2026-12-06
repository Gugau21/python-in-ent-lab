"""Stories for the flat: timed events drive the rooms, the rooms produce readings.

Each Scenario is deterministic for its seed, so the committed files in
data/scenarios/ can be regenerated exactly with `uv run simulate.py --write-all`.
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
                  "The window stays closed: by about 02:00 CO2 passes 1400 ppm and stays "
                  "there until morning — the night when you wake up tired.")),
        start=_day(5, 22, 0), minutes=9 * 60 + 30,
        make_rooms=lambda: [Bedroom()], outdoor=_cold_night,
        events=(Event("22:30", "bedroom", "people", "Go to bed", 2),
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
        make_rooms=lambda: [Kitchen()], outdoor=_autumn, events=tuple(events), seed=31)


def _weather_front() -> Scenario:
    falling = tuple(Event(f"{hour:02d}:00", "outdoor", "outdoor", "Pressure falling",
                          {"pressure": 1018.0 - 2.0 * (hour - 8)}, show=False)
                    for hour in range(9, 17))
    return Scenario(
        key="weather_front",
        title="Weather front: the barometer warns first",
        story=("The balcony barometer drops 16 hPa between 08:00 and 16:00. Two hours "
               "later the front arrives: it turns cold (2 °C) and the air gets dusty "
               "(PM2.5 35 µg/m³). Airing the flat at 19:00 in that weather chills the "
               "office and bedroom by several degrees and lets the dust in."),
        start=_day(6, 6, 0), minutes=24 * 60,
        make_rooms=lambda: [Office(), Bedroom(), Kitchen(), Balcony()],
        outdoor=lambda: Outdoor(temperature=12.0, humidity=70.0, pressure=1018.0, pm25=8.0),
        events=(Event("08:00", "outdoor", "outdoor", "Pressure starts falling",
                      {"pressure": 1018.0}),
                *falling,
                Event("09:00", "office", "people", "Start work", 1),
                Event("18:00", "outdoor", "outdoor", "Front arrives: 2 °C, PM2.5 35",
                      {"temperature": 2.0, "humidity": 92.0, "pm25": 35.0}),
                Event("18:00", "office", "people", "Finish work", 0),
                Event("19:00", "office", "window", "Airing in the cold", "open"),
                Event("19:00", "bedroom", "window", "Airing in the cold", "open", show=False),
                Event("20:00", "office", "window", "Windows closed", "closed"),
                Event("20:00", "bedroom", "window", "Windows closed", "closed", show=False),
                Event("23:00", "bedroom", "people", "Go to bed", 2)),
        seed=41)


SCENARIOS: dict[str, Scenario] = {s.key: s for s in (
    Scenario(
        key="office_day",
        title="Office day: the window stays closed",
        story=("One person works from 09:00 with the window closed. CO2 climbs steadily, "
               "passes 1400 ppm before lunch — headache and poor focus — and keeps rising. "
               "At 15:00 the window is opened for 40 minutes and CO2 falls back to outdoor "
               "levels within half an hour, then starts climbing again."),
        start=_day(5, 8, 30), minutes=10 * 60,
        make_rooms=lambda: [Office()], outdoor=_autumn,
        events=(Event("09:00", "office", "people", "Arrive at work", 1),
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
