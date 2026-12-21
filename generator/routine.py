"""Day plans: who is where, which window is open, what is on the stove.

Two people live in the flat:

* ``a`` works from home in the office on weekdays;
* ``b`` commutes and is away during the working day.

Every day gets its own plan, drawn at random from habits (wake-up time, how
often the office window gets opened, whether dinner is fried and the hood is
on...). A plan is a set of minute-by-minute lists for one calendar day, so the
physics model only has to look up ``plan.cooking[minute]``.

One day can be the **story day** from our presentation. Its plan is fixed, so
the four scenarios on slides 8-11 happen at the times shown there.

Plans are drawn from a random generator seeded with (seed, date), so a date
always gets the same plan, whatever range of days you generate.
"""
import random
from dataclasses import dataclass, field
from datetime import date

DAY = 1440  # minutes
PEOPLE = ("a", "b")
FLAT = "flat"  # the rooms without sensors: living room, hall, bathroom


def hm(text: str) -> int:
    """'07:05' -> minute of the day."""
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


@dataclass(frozen=True)
class Night:
    """How the bedroom is set up for the night that starts this evening."""

    lights_out: int        # minute of the day both go to sleep
    door_open: bool
    window: float          # 0 = shut, 0.2 = tilted


@dataclass
class DayPlan:
    day: date
    kind: str  # weekday | weekend | story
    where: dict[str, list[str | None]] = field(default_factory=dict)  # person -> room, None = away
    activity: dict[str, list[str]] = field(default_factory=dict)      # sleep | rest | active
    window: dict[str, list[float]] = field(default_factory=dict)      # room -> opening 0..1
    door_open: dict[str, list[bool]] = field(default_factory=dict)    # office / bedroom door
    cooking: list[float] = field(default_factory=lambda: [0.0] * DAY)  # hob power 0..1
    frying: list[float] = field(default_factory=lambda: [0.0] * DAY)
    boiling: list[float] = field(default_factory=lambda: [0.0] * DAY)
    burning: list[float] = field(default_factory=lambda: [0.0] * DAY)  # 0..1, how badly
    hood: list[bool] = field(default_factory=lambda: [False] * DAY)
    heating_boost: dict[str, float] = field(default_factory=dict)  # room -> extra °C today
    night: Night | None = None  # tonight's bedroom set-up, used by tomorrow's plan too

    def __post_init__(self):
        for person in PEOPLE:
            self.where.setdefault(person, [FLAT] * DAY)
            self.activity.setdefault(person, ["rest"] * DAY)
        for room in ("office", "bedroom", "kitchen"):
            self.window.setdefault(room, [0.0] * DAY)
        for room in ("office", "bedroom"):
            self.door_open.setdefault(room, [True] * DAY)

    # ------------------------------------------------------------ building
    def be(self, person: str, room: str | None, start: int, end: int, activity: str = "rest"):
        start, end = max(0, start), min(DAY, end)
        for m in range(start, end):
            self.where[person][m] = room
            self.activity[person][m] = activity

    def set(self, series: list, start: int, end: int, value) -> None:
        start, end = max(0, start), min(DAY, end)
        series[start:end] = [value] * max(0, end - start)

    def open_window(self, room: str, start: int, end: int, opening: float = 1.0) -> None:
        self.set(self.window[room], start, end, opening)

    def cook(self, start: int, end: int, power: float, dish: str, hood_from: int | None = None,
             burn: tuple[int, int] | None = None) -> None:
        self.set(self.cooking, start, end, power)
        if dish == "fry":
            self.set(self.frying, start, end, 1.0)
        elif dish == "boil":
            self.set(self.boiling, start, end, 1.0)
        if hood_from is not None:
            self.set(self.hood, hood_from, end + 5, True)
        if burn is not None:
            b0, b1 = burn
            for m in range(b0, min(b1, DAY)):
                self.burning[m] = (m - b0 + 1) / (b1 - b0)  # gets worse until the pan comes off

    def sleep(self, start: int, end: int, door_open: bool, window: float) -> None:
        for person in PEOPLE:
            self.be(person, "bedroom", start, end, "sleep")
        self.set(self.door_open["bedroom"], start, end, door_open)
        if window:
            self.set(self.window["bedroom"], start, end, window)


# ------------------------------------------------------------------ helpers
def _t(rng: random.Random, centre: str | int, spread: float) -> int:
    """A random minute of the day around `centre`."""
    base = hm(centre) if isinstance(centre, str) else centre
    return round(base + rng.gauss(0, spread))


def _night(rng: random.Random, plan_kind: str, warm: bool) -> Night:
    lights_out = _t(rng, "23:00" if plan_kind == "weekday" else "23:40", 25)
    lights_out = min(lights_out, DAY - 10)
    roll = rng.random()
    if roll < (0.65 if warm else 0.30):
        return Night(lights_out, False, round(rng.uniform(0.08, 0.15), 2))
    if roll < (0.85 if warm else 0.65):
        return Night(lights_out, True, 0.0)
    return Night(lights_out, False, 0.0)


def _start_day(plan: DayPlan, previous: Night | None, wake: int) -> None:
    """The end of last night: both asleep in the bedroom until `wake`."""
    night = previous or Night(0, True, 0.0)
    plan.sleep(0, wake, night.door_open, night.window)


def _end_day(plan: DayPlan, night: Night) -> None:
    for person in PEOPLE:
        plan.be(person, "bedroom", night.lights_out - 20, night.lights_out, "active")
    plan.sleep(night.lights_out, DAY, night.door_open, night.window)
    plan.night = night


def _dinner(plan: DayPlan, rng: random.Random, start: int) -> None:
    length = rng.randint(50, 75)
    for person in PEOPLE:
        plan.be(person, "kitchen", start, start + length, "active")
    cook_start = start + rng.randint(5, 15)
    cook_end = cook_start + rng.randint(20, 40)
    dish = rng.choices(("fry", "boil", "bake"), (0.4, 0.35, 0.25))[0]
    hood_roll = rng.random()
    hood_from = cook_start if hood_roll < 0.55 else (cook_start + rng.randint(8, 20) if hood_roll < 0.7 else None)
    burn = None
    if dish == "fry" and rng.random() < 0.07:
        b0 = cook_start + rng.randint(5, 15)
        burn = (b0, min(cook_end, b0 + rng.randint(4, 10)))
        if hood_from is None or hood_from > burn[1]:
            hood_from = burn[1] + 1  # smoke makes everyone switch the hood on
    plan.cook(cook_start, cook_end, 1.0, dish, hood_from, burn)
    if burn is not None or rng.random() < 0.3:
        w0 = cook_end - rng.randint(0, 5) if burn is None else burn[1] + 1
        plan.open_window("kitchen", w0, w0 + rng.randint(5, 15))


def _office_airings(plan: DayPlan, rng: random.Random, start: int, end: int) -> None:
    if rng.random() < 0.25:  # a forgetful day: the window stays shut
        return
    for hour in range(start + 60, end - 30, 60):
        if rng.random() < 0.3:
            w0 = hour + rng.randint(-15, 15)
            plan.open_window("office", w0, w0 + rng.randint(5, 12))


# -------------------------------------------------------------------- plans
def weekday(day: date, rng: random.Random, previous: Night | None, warm: bool) -> DayPlan:
    plan = DayPlan(day, "weekday")
    wake = _t(rng, "06:45", 15)
    _start_day(plan, previous, wake)
    for person in PEOPLE:
        plan.be(person, "bedroom", wake, wake + 10, "active")
    if rng.random() < 0.55:
        w0 = wake + rng.randint(2, 8)
        plan.open_window("bedroom", w0, w0 + rng.randint(5, 15))
    breakfast = wake + rng.randint(18, 25)
    for person in PEOPLE:
        plan.be(person, "kitchen", breakfast, breakfast + rng.randint(25, 35), "active")
    if rng.random() < 0.6:
        c0 = breakfast + rng.randint(3, 8)
        plan.cook(c0, c0 + rng.randint(6, 12), 0.4, rng.choice(("boil", "fry")),
                  c0 if rng.random() < 0.4 else None)

    # b commutes
    leave = breakfast + 35
    plan.be("b", None, leave, _t(rng, "17:40", 25))

    # a works in the office with the door shut
    work = _t(rng, "08:00", 12)
    lunch = _t(rng, "12:30", 15)
    back = lunch + rng.randint(35, 50)
    done = _t(rng, "17:10", 25)
    for start, end in ((work, lunch), (back, done)):
        plan.be("a", "office", start, end, "rest")
        plan.set(plan.door_open["office"], start, end, False)
        _office_airings(plan, rng, start, end)
    plan.be("a", "kitchen", lunch, back - 5, "active")
    if rng.random() < 0.5:
        c0 = lunch + 5
        plan.cook(c0, c0 + rng.randint(12, 20), 0.7, rng.choice(("fry", "boil")),
                  c0 if rng.random() < 0.6 else None)

    _dinner(plan, rng, _t(rng, "18:30", 25))
    if rng.random() < 0.25:  # an evening in the office: games or homework
        e0 = _t(rng, "20:30", 20)
        plan.be("a", "office", e0, e0 + rng.randint(60, 120), "rest")
    _end_day(plan, _night(rng, "weekday", warm))
    return plan


def weekend(day: date, rng: random.Random, previous: Night | None, warm: bool) -> DayPlan:
    plan = DayPlan(day, "weekend")
    wake = _t(rng, "08:45", 35)
    _start_day(plan, previous, wake)
    for person in PEOPLE:
        plan.be(person, "bedroom", wake, wake + 20, "active")
    if rng.random() < 0.5:
        w0 = wake + rng.randint(5, 15)
        plan.open_window("bedroom", w0, w0 + rng.randint(5, 20))
    brunch = wake + rng.randint(25, 45)
    for person in PEOPLE:
        plan.be(person, "kitchen", brunch, brunch + rng.randint(45, 75), "active")
    c0 = brunch + rng.randint(5, 10)
    c1 = c0 + rng.randint(15, 30)
    burn = (c0 + 8, c0 + 8 + rng.randint(3, 8)) if rng.random() < 0.05 else None
    plan.cook(c0, c1, 0.8, rng.choices(("fry", "boil"), (0.6, 0.4))[0],
              c0 if rng.random() < 0.6 else None, burn if burn and burn[1] <= c1 else None)

    after = brunch + 80
    if rng.random() < 0.55:  # out for the afternoon
        out = _t(rng, "12:30", 50)
        back = out + rng.randint(150, 300)
        for person in PEOPLE:
            plan.be(person, None, max(out, after), back)
        after = back
    if rng.random() < 0.3:
        o0 = max(after + 15, _t(rng, "16:00", 45))
        plan.be("a", "office", o0, o0 + rng.randint(60, 150), "rest")
        plan.set(plan.door_open["office"], o0, o0 + 150, False)
        _office_airings(plan, rng, o0, o0 + 150)
    _dinner(plan, rng, max(after + 20, _t(rng, "19:00", 35)))
    _end_day(plan, _night(rng, "weekend", warm))
    return plan


#: The night before the story day: shut door, no window (slide 10).
STORY_NIGHT = Night(hm("23:00"), False, 0.0)


def story(day: date, previous: Night | None) -> DayPlan:
    """The day from our presentation. Times match slides 8-11."""
    plan = DayPlan(day, "story")
    plan.heating_boost["bedroom"] = 2.2  # the heated bedroom that gets too dry (slide 12)

    # Scenario 3: CO₂ builds up in the bedroom overnight; window opened at 07:30.
    wake = hm("07:30")
    _start_day(plan, previous or STORY_NIGHT, wake)
    for person in PEOPLE:
        plan.be(person, "bedroom", wake, wake + 15, "active")
    plan.open_window("bedroom", wake, wake + 20, 1.0)
    for person in PEOPLE:
        plan.be(person, "kitchen", hm("07:45"), hm("08:00"), "active")
    plan.be("b", None, hm("08:00"), hm("17:45"))

    # Scenario 4: long office work, one 10-minute airing at noon.
    plan.be("a", "office", hm("08:00"), hm("18:00"), "rest")
    plan.set(plan.door_open["office"], hm("08:00"), hm("18:00"), False)
    plan.open_window("office", hm("12:00"), hm("12:10"), 1.0)

    # Scenario 2: smoky cooking almost sets off the alarm.
    for person in PEOPLE:
        plan.be(person, "kitchen", hm("18:05"), hm("19:00"), "active")
    plan.cook(hm("18:20"), hm("18:35"), 1.0, "fry", burn=(hm("18:24"), hm("18:35")))
    plan.set(plan.hood, hm("18:36"), hm("19:05"), True)
    plan.set(plan.window["kitchen"], hm("18:36"), hm("18:56"), 1.0)

    # Scenario 1 (smog) and the falling pressure are outdoor: see weather.py.
    _end_day(plan, Night(hm("23:20"), True, 0.0))
    return plan


def demo_story(day: date, previous: Night | None) -> DayPlan:
    """Live-presentation morning story paced for ~2 minutes at --speed 30 (08:10 -> 09:10).

    1. 08:16: wake up with high bedroom CO₂ (>2000 ppm), open bedroom window (0.6) -> CO₂ & temp fall gradually.
    2. 08:26: while bedroom is still airing, start frying breakfast -> kitchen smoke & CO₂ climb steadily.
    3. 08:44: bedroom has cooled below 18 °C ("Too cold"), close bedroom window -> temp warms back up.
    4. 08:52: kitchen smoke nears alarm (~7.3, <8.0) and CO₂ >1100 ppm; open kitchen window + hood -> both fall.
    """
    plan = DayPlan(day, "story")

    wake = hm("08:16")
    _start_day(plan, previous or STORY_NIGHT, wake)

    # 1) Wake up and air the bedroom gradually; 3) close window at 08:44 once it gets too cold (<18 °C).
    for person in PEOPLE:
        plan.be(person, "bedroom", wake, hm("08:22"), "active")
    plan.set(plan.door_open["bedroom"], wake, hm("08:44"), False)
    plan.open_window("bedroom", wake, hm("08:44"), 0.60)

    # 2) Move to the kitchen and start cooking while the bedroom is still airing (slow burn ramp).
    for person in PEOPLE:
        plan.be(person, "kitchen", hm("08:22"), hm("09:10"), "active")
    plan.cook(hm("08:26"), hm("08:52"), 1.0, "fry")
    b0, b1 = hm("08:30"), hm("08:52")
    for m in range(b0, b1):
        plan.burning[m] = 0.60 * (m - b0 + 1) / (b1 - b0)

    # 4) Near smoke alarm -> open kitchen window and switch on hood so smoke and CO₂ drop smoothly.
    plan.set(plan.hood, hm("08:52"), hm("09:10"), True)
    plan.open_window("kitchen", hm("08:52"), hm("09:04"), 0.45)

    # Normal rest of the day if live mode continues running.
    plan.be("a", "office", hm("09:15"), hm("17:30"), "rest")
    plan.set(plan.door_open["office"], hm("09:15"), hm("17:30"), False)
    plan.open_window("office", hm("12:30"), hm("12:40"), 1.0)
    plan.be("b", None, hm("09:15"), hm("17:45"))
    _end_day(plan, Night(hm("23:20"), True, 0.0))
    return plan


class Planner:
    """Plans day after day, so last night's bedroom set-up carries into the morning."""

    def __init__(self, seed: int, story_days: frozenset[date] = frozenset(),
                 is_warm=lambda day: day.month in (5, 6, 7, 8, 9),
                 story_kind: str = "slides"):
        self.seed = seed
        self.story_days = story_days
        self.is_warm = is_warm
        self.story_kind = story_kind
        self._plans: dict[date, DayPlan] = {}

    def plan(self, day: date) -> DayPlan:
        if day not in self._plans:
            previous = self._plans.get(date.fromordinal(day.toordinal() - 1))
            self._plans[day] = self._draw(day, previous.night if previous else None)
            self._plans.pop(date.fromordinal(day.toordinal() - 3), None)  # keep memory small
        return self._plans[day]

    def _draw(self, day: date, previous: Night | None) -> DayPlan:
        if day in self.story_days:
            return demo_story(day, previous) if self.story_kind == "demo" else story(day, previous)
        rng = random.Random(f"{self.seed}:plan:{day.isoformat()}")
        make = weekend if day.weekday() >= 5 else weekday
        plan = make(day, rng, previous, self.is_warm(day))
        tomorrow = date.fromordinal(day.toordinal() + 1)
        if tomorrow in self.story_days:
            # Replace tonight with the closed-door night of slide 10.
            evening = STORY_NIGHT.lights_out - 60
            for person in PEOPLE:
                plan.be(person, FLAT, evening, STORY_NIGHT.lights_out, "rest")
            plan.set(plan.window["bedroom"], evening, DAY, 0.0)
            plan.set(plan.door_open["bedroom"], evening, DAY, True)
            _end_day(plan, STORY_NIGHT)
        return plan
