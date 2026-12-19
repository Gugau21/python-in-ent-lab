"""The four scenarios of the presentation (slides 8-11), from the story day's data.

The generator replays the slides on one day (metadata.json's "story_day",
docs/DATA_GENERATOR.md section 4). `story_scenarios(ds)` finds that day and
returns, for each scenario, the chart data plus the side panel: the big number,
its badge, "what the graph shows" (written from the data, not copied from the
slides) and "what to do".

    for s in story_scenarios(ds):
        s.kicker, s.title           # "SCENARIO 2 · KITCHEN · SMOKE DENSITY", "Smoky cooking ..."
        s.timeline                  # graphics.Timeline: series, zones, events, now, peak
        s.headline_caption          # "PEAK, 18:34"
        s.headline.value_text       # "7.2"
        s.badge, s.badge_level      # "90 % of the alarm level", "attention"
        s.shows, s.todo             # the two paragraphs of the side panel
        s.events, s.marks, s.thresholds   # what to annotate on the chart
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import pandas as pd

from .graphics import Point, Timeline, metric_timeline, point_at
from .pipeline import Dataset
from .rules import ACT, ATTENTION, SMOKE_ALARM, format_value


@dataclass(frozen=True)
class Mark:
    """A point to highlight and label on a scenario chart."""
    time: pd.Timestamp
    value: float
    label: str
    level: str


@dataclass(frozen=True, eq=False)
class Scenario:
    key: str                  # "smog", "smoke", "bedroom_co2", "office_co2"
    number: int               # 1-4, as on the slides
    kicker: str               # "SCENARIO 1 · BALCONY · PM2.5"
    title: str                # the slide's headline
    room: str
    metric: str
    timeline: Timeline
    headline: Point           # the big number of the side panel
    headline_caption: str     # "NOW, 19:59", "PEAK, 18:34", "AT NOON"
    badge: str                # "Bad (GIOŚ index)", "90 % of the alarm level"
    badge_level: str          # "ok" | "attention" | "act"
    shows: str                # "What the graph shows", computed from the data
    todo: str                 # "What to do"
    source_note: str          # footnote: where the zones come from
    events: pd.DataFrame      # time, kind, label: the moments to annotate (part of timeline.events)
    marks: tuple[Mark, ...]   # labelled points
    thresholds: tuple[tuple[float, str], ...] = ()   # horizontal lines: (value, label)


def story_scenarios(ds: Dataset, *, alarm: float = SMOKE_ALARM) -> list[Scenario]:
    """The scenarios of the story day, in slide order.

    Empty when the data has no story day; a scenario whose time window is not
    (fully) in the data is left out.
    """
    day = ds.story_day
    if day is None:
        return []
    found = (build(ds, day, alarm) for build in _BUILDERS)
    return [s for s in found if s is not None]


# ---- the four scenarios -----------------------------------------------------------

def _smog(ds: Dataset, day: date, alarm: float) -> Scenario | None:
    """Scenario 1: bad outdoor air, the last point is red (slide 8)."""
    start, end = _at(ds, day - timedelta(days=1), "20:00"), _at(ds, day, "20:00")
    if not _covers(ds, "balcony", "pm25", _at(ds, day, "14:00"), _at(ds, day, "19:59")):
        return None
    tl = metric_timeline(ds, "balcony", "pm25", start=start, end=end, alarm=alarm)
    now = tl.now
    recent = _raw(ds, "balcony", "pm25", now.time - timedelta(hours=6), now.time)
    low_time, low_value = recent.idxmin(), float(recent.min())
    shows = f"The latest reading is in the “{now.zone}” zone"
    if now.value - low_value >= 5:
        shows += f" and has climbed since {low_time:%H:%M} (from {format_value('pm25', low_value)})."
    else:
        shows += "."
    todo = {
        ACT: "Don't go outside; keep the windows shut.",
        ATTENTION: "Limit time outside; air the flat only briefly.",
    }.get(now.level, "The outdoor air is fine: a good time to air the flat.")
    return Scenario(
        "smog", 1, _kicker(ds, 1, "balcony", "pm25"), "Bad outdoor air: the last point is red",
        "balcony", "pm25", tl, now, f"NOW, {now.time:%H:%M}", f"{now.zone} (GIOŚ index)", now.level,
        shows, todo, "Zones: Polish air quality index (GIOŚ) bands for PM2.5, in µg/m³.",
        _events(tl, "smog"),
        (Mark(now.time, now.value, f"Now: {now.value_text}, in “{now.zone}”", now.level),),
    )


def _smoke(ds: Dataset, day: date, alarm: float) -> Scenario | None:
    """Scenario 2: smoky cooking almost set off the alarm (slide 9)."""
    start, end = _at(ds, day, "18:00"), _at(ds, day, "19:00")
    if not _covers(ds, "kitchen", "smoke", start, end):
        return None
    tl = metric_timeline(ds, "kitchen", "smoke", start=start, end=end, alarm=alarm)
    peak, warning = tl.peak, alarm / 2
    raw = _raw(ds, "kitchen", "smoke", start, end)
    cooking = _first_event(tl, "cooking_start")

    if peak.value >= alarm:
        shows = f"Smoke reached the alarm level at {_first_at_least(raw, alarm):%H:%M}."
    else:
        after = raw if cooking is None else raw[raw.index >= cooking["time"]]
        crossing = _first_at_least(after, warning)
        if crossing is None:
            shows = f"Smoke stayed in the normal band; the peak was {peak.value_text} % obs/m."
        else:
            if cooking is None:
                lead = f"at {crossing:%H:%M}"
            else:
                what = "frying" if "fry" in cooking["label"].lower() else "cooking"
                lead = f"{_minutes(crossing - cooking['time'])} minutes after {what} began"
            shows = (f"Smoke crossed into the warning band {lead} and stopped "
                     f"{alarm - peak.value:.1f} below the alarm line.")
    return Scenario(
        "smoke", 2, _kicker(ds, 2, "kitchen", "smoke"), "Smoky cooking almost set off the alarm",
        "kitchen", "smoke", tl, peak, f"PEAK, {peak.time:%H:%M}",
        f"{round(100 * peak.value / alarm)} % of the alarm level", peak.level,
        shows, "Open window; cooker hood on",
        f"The {alarm:.1f} % obs/m alarm level is an example; the real one comes from the detector's datasheet.",
        _events(tl, "cooking_start", "hood_on"),
        (Mark(peak.time, peak.value, f"Peak {peak.value_text}", peak.level),),
        ((alarm, f"Alarm level {alarm:.1f}"),),
    )


def _bedroom_co2(ds: Dataset, day: date, alarm: float) -> Scenario | None:
    """Scenario 3: CO₂ builds up in the bedroom overnight (slide 10)."""
    evening = day - timedelta(days=1)
    start, end = _at(ds, evening, "22:00"), _at(ds, day, "09:00")
    if not _covers(ds, "bedroom", "co2", _at(ds, evening, "23:00"), _at(ds, day, "08:00")):
        return None
    tl = metric_timeline(ds, "bedroom", "co2", start=start, end=end, alarm=alarm)
    peak = tl.peak
    raw = _raw(ds, "bedroom", "co2", start, end)
    over_1000, over_2000 = _first_at_least(raw, 1000), _first_at_least(raw, 2000)

    marks = []
    if over_1000 is None:
        shows = "CO₂ stayed in the “Fine” zone all night."
    else:
        shows = f"Overnight, CO₂ passed {format_value('co2', 1000)} ppm at {over_1000:%H:%M}"
        shows += f" and {format_value('co2', 2000)} at {over_2000:%H:%M}." if over_2000 is not None else "."
        marks.append(Mark(over_1000, float(raw.loc[over_1000]),
                          f"{format_value('co2', 1000)} ppm at {over_1000:%H:%M}", ATTENTION))
    opened = _first_event(tl, "window_open")
    if opened is not None:
        cleared = raw[(raw.index > opened["time"]) & (raw < 1000)]
        if not cleared.empty and raw.loc[:opened["time"]].iloc[-1] >= 1000:
            shows += (f" An open window brought it under {format_value('co2', 1000)} in "
                      f"{_minutes(cleared.index[0] - opened['time'])} minutes.")
    marks.append(Mark(peak.time, peak.value, f"{peak.value_text} ppm", peak.level))
    return Scenario(
        "bedroom_co2", 3, _kicker(ds, 3, "bedroom", "co2"), "CO₂ builds up in the bedroom overnight",
        "bedroom", "co2", tl, peak, f"PEAK, {peak.time:%H:%M}", peak.zone, peak.level, shows,
        "Air the bedroom right after waking; leave a window ajar or the door open at night.",
        "Zones: German Environment Agency (UBA) guide values for indoor CO₂.",
        _events(tl, "sleep", "window_open"), tuple(marks),
    )


def _office_co2(ds: Dataset, day: date, alarm: float) -> Scenario | None:
    """Scenario 4: long office work, why we open the window (slide 11)."""
    start, end = _at(ds, day, "08:00"), _at(ds, day, "18:00")
    if not _covers(ds, "office", "co2", start, end):
        return None
    tl = metric_timeline(ds, "office", "co2", start=start, end=end, alarm=alarm)
    raw = _raw(ds, "office", "co2", start, end)
    first_time, first_value = raw.index[0], float(raw.iloc[0])
    opened = _first_event(tl, "window_open")
    before = raw[raw.index < opened["time"]] if opened is not None else raw.iloc[0:0]

    if before.empty:
        headline = tl.now
        caption = f"NOW, {headline.time:%H:%M}"
        shows = (f"Nobody aired the office: CO₂ went from {format_value('co2', first_value)} "
                 f"to {headline.value_text} ppm.")
    else:
        headline = point_at(ds, "office", "co2", before.index[-1], alarm=alarm)
        noon = _at(ds, day, "12:00")
        near_noon = abs(opened["time"] - noon) <= timedelta(minutes=15)
        caption = "AT NOON" if near_noon else f"BEFORE AIRING, {headline.time:%H:%M}"
        closed = _first_event(tl, "window_close", after=opened["time"])
        airing_end = closed["time"] if closed is not None else opened["time"] + timedelta(minutes=30)
        after = raw.loc[opened["time"]:airing_end + timedelta(minutes=15)]
        hours = round((opened["time"] - first_time) / timedelta(hours=1))
        shows = (f"{hours} hours of work took CO₂ from {format_value('co2', first_value)} "
                 f"to {headline.value_text} ppm.")
        if not after.empty:
            airing = (f"{_minutes(airing_end - opened['time'])} minutes of fresh air"
                      if closed is not None else "Fresh air")
            shows += f" {airing} brought it to {format_value('co2', float(after.min()))}."
    marks = (Mark(headline.time, headline.value, f"{headline.value_text} ppm", headline.level),)
    if tl.now.time != headline.time:
        marks += (Mark(tl.now.time, tl.now.value, f"{tl.now.value_text} ppm", tl.now.level),)
    return Scenario(
        "office_co2", 4, _kicker(ds, 4, "office", "co2"), "Long office work: why we open the window",
        "office", "co2", tl, headline, caption, headline.zone, headline.level, shows,
        f"Air for 5–10 minutes when CO₂ reaches the “Ventilate” zone ({format_value('co2', 1000)} ppm).",
        "Zones: UBA guide values for CO₂.",
        _events(tl, "window_open"), marks,
    )


_BUILDERS: tuple[Callable[[Dataset, date, float], Scenario | None], ...] = (
    _smog, _smoke, _bedroom_co2, _office_co2,
)


# ---- helpers ----------------------------------------------------------------------

def _at(ds: Dataset, day: date, hhmm: str) -> pd.Timestamp:
    return ds.time(datetime.combine(day, time.fromisoformat(hhmm)))


def _covers(ds: Dataset, room: str, metric: str, first: pd.Timestamp, last: pd.Timestamp) -> bool:
    """Whether the stream has readings from `first` (or earlier) to `last` (or later)."""
    values = ds.series(room, metric)
    return not values.empty and values.index[0] <= first and values.index[-1] >= last


def _raw(ds: Dataset, room: str, metric: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    return ds.series(room, metric).loc[start:end]


def _first_at_least(values: pd.Series, threshold: float) -> pd.Timestamp | None:
    hits = values[values >= threshold]
    return None if hits.empty else hits.index[0]


def _first_event(tl: Timeline, kind: str, after: pd.Timestamp | None = None) -> dict | None:
    events = tl.events[tl.events["kind"] == kind]
    if after is not None:
        events = events[events["time"] > after]
    return None if events.empty else events.iloc[0].to_dict()


def _events(tl: Timeline, *kinds: str) -> pd.DataFrame:
    return tl.events[tl.events["kind"].isin(kinds)].reset_index(drop=True)


def _minutes(span: timedelta) -> int:
    return round(span / timedelta(minutes=1))


def _kicker(ds: Dataset, number: int, room: str, metric: str) -> str:
    return f"SCENARIO {number} · {ds.room(room)['label'].upper()} · {ds.metric(metric)['label'].upper()}"
