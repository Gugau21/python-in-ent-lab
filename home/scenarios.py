"""Day plans: who is where, which window is open, what is on the stove.

A plan is a list of time spans inside one day. The simulator asks
`DayPlan.conditions(minute)` every simulated minute and turns the answer into
physics. Everything here is plain data, so a run is fully deterministic.
"""
from dataclasses import dataclass, field


def hm(text: str) -> int:
    """'07:05' -> minute of the day."""
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


@dataclass(frozen=True)
class Span:
    kind: str    # presence | window | cook | burn | hood
    room: str
    start: int   # minute of the day, inclusive
    end: int     # minute of the day, exclusive
    value: float | str = 1.0  # activity name, window opening, cooking intensity
    label: str | None = None      # event shown on charts at `start`
    end_label: str | None = None  # event shown on charts at `end`


def span(kind, room, start, end, value=1.0, label=None, end_label=None) -> Span:
    return Span(kind, room, hm(start), hm(end), value, label, end_label)


@dataclass
class Conditions:
    """What is going on in the flat during one minute."""

    where: str | None = None      # room the resident is in (None = not monitored)
    activity: str = "away"        # sleep | rest | active | away
    windows: dict[str, float] = field(default_factory=dict)  # room -> opening 0..1
    cooking: float = 0.0          # stove intensity in the kitchen
    burning: bool = False
    hood: bool = False


ACTIVITY_TEXT = {
    "sleep": "sleeping in the {room}",
    "rest": "working in the {room}",
    "active": "busy in the {room}",
}


@dataclass(frozen=True)
class DayPlan:
    key: str
    title: str
    spans: tuple[Span, ...]
    storm: bool = False  # a weather front passes this day

    def conditions(self, minute: int) -> Conditions:
        now = Conditions()
        for s in self.spans:
            if not s.start <= minute < s.end:
                continue
            if s.kind == "presence":
                now.where, now.activity = s.room, str(s.value)
            elif s.kind == "window":
                now.windows[s.room] = float(s.value)
            elif s.kind == "cook":
                now.cooking = float(s.value)
            elif s.kind == "burn":
                now.burning = True
            elif s.kind == "hood":
                now.hood = True
        return now

    def events(self) -> list[tuple[int, str, str]]:
        """(minute, room, label) for every labelled span edge, in time order."""
        found = []
        for s in self.spans:
            if s.label:
                found.append((s.start, s.room, s.label))
            if s.end_label:
                found.append((s.end, s.room, s.end_label))
        return sorted(found)


# A calm day with good habits: tilted bedroom window at night, short airings,
# the hood always on while cooking. Values stay mostly in their green zones.
NORMAL_DAY = DayPlan(
    "normal",
    "Ordinary day, good habits",
    (
        span("presence", "bedroom", "00:00", "07:00", "sleep"),
        span("window", "bedroom", "00:00", "06:55", 0.25),
        span("presence", "bedroom", "07:00", "07:15", "active", "Wake up"),
        span("window", "bedroom", "07:00", "07:12", 1.0),
        span("presence", "kitchen", "07:15", "07:50", "active", "Breakfast"),
        span("cook", "kitchen", "07:25", "07:35", 0.5),
        span("hood", "kitchen", "07:25", "07:40"),
        span("presence", "office", "08:30", "12:30", "rest", "Start work"),
        span("window", "office", "10:00", "10:08", 1.0),
        span("window", "office", "11:30", "11:38", 1.0),
        span("presence", "kitchen", "12:30", "13:15", "active", "Lunch"),
        span("cook", "kitchen", "12:40", "13:00", 0.9),
        span("hood", "kitchen", "12:40", "13:10"),
        span("presence", "office", "13:15", "17:30", "rest"),
        span("window", "office", "14:30", "14:38", 1.0),
        span("window", "office", "16:00", "16:08", 1.0),
        span("presence", "kitchen", "18:30", "19:15", "active", "Dinner"),
        span("cook", "kitchen", "18:35", "19:05", 1.0),
        span("hood", "kitchen", "18:35", "19:15"),
        span("presence", "bedroom", "22:45", "23:10", "active"),
        span("presence", "bedroom", "23:10", "24:00", "sleep", "Bedtime"),
        span("window", "bedroom", "23:10", "24:00", 0.25),
    ),
)

# The story day: a closed bedroom at night, a long stuffy session in the
# office, a pan that burns at lunch, a steamy dinner without the hood, and a
# weather front with rain in the evening.
WORKDAY = DayPlan(
    "workday",
    "Busy workday: closed windows, burnt lunch, storm front",
    (
        span("presence", "bedroom", "00:00", "07:00", "sleep"),
        span("presence", "bedroom", "07:00", "07:20", "active", "Wake up"),
        span("window", "bedroom", "07:05", "07:20", 1.0, "Bedroom window open", "Bedroom window closed"),
        span("presence", "kitchen", "07:20", "07:55", "active", "Breakfast"),
        span("cook", "kitchen", "07:30", "07:40", 0.6),
        span("hood", "kitchen", "07:30", "07:42"),
        span("presence", "office", "08:30", "13:00", "rest", "Arrive at work"),
        span("window", "office", "11:40", "12:05", 1.0, "Office window open", "Office window closed"),
        span("presence", "kitchen", "13:00", "13:50", "active", "Lunch break"),
        span("cook", "kitchen", "13:05", "13:28", 1.0),
        span("burn", "kitchen", "13:15", "13:23", label="Pan burning!"),
        span("hood", "kitchen", "13:21", "13:50", label="Hood on"),
        span("window", "kitchen", "13:24", "13:45", 1.0, "Kitchen window open", "Kitchen window closed"),
        span("presence", "office", "13:50", "18:00", "rest", "Back to work", "Go home"),
        span("presence", "kitchen", "18:30", "19:30", "active", "Dinner: pasta, no hood"),
        span("cook", "kitchen", "18:40", "19:15", 1.0),
        span("presence", "bedroom", "22:40", "23:00", "active"),
        span("presence", "bedroom", "23:00", "24:00", "sleep", "Bedtime, door closed"),
    ),
    storm=True,
)

PLANS = {p.key: p for p in (NORMAL_DAY, WORKDAY)}


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    description: str
    first_day: DayPlan
    other_days: DayPlan

    def plan_for(self, day_index: int) -> DayPlan:
        """Day 0 is the day the live run starts; earlier days are history."""
        if day_index == 0:
            return self.first_day
        if day_index > 0:
            # Later days repeat the habits without repeating the storm.
            return DayPlan(self.other_days.key, self.other_days.title, self.other_days.spans)
        return NORMAL_DAY


SCENARIOS = {
    "workday": Scenario(
        "workday",
        "Busy workday",
        "Stuffy bedroom overnight, CO₂ build-up in the office, a burnt pan, "
        "a steamy dinner and a storm front in the evening.",
        WORKDAY,
        WORKDAY,
    ),
    "normal": Scenario(
        "normal",
        "Normal live data",
        "An ordinary day with good ventilation habits and calm weather.",
        NORMAL_DAY,
        NORMAL_DAY,
    ),
}
