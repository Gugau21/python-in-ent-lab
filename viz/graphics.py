"""Shape a Dataset for each graphic of the presentation (slides 4-12).

Each function takes a Dataset (the end of the pipeline) and returns plain data:
DataFrames and small frozen dataclasses. They draw nothing; app.py decides how
the data looks.

    latest(ds)                          one row per stream: newest value, its badge, 3-hour change
    live_tiles(ds)                      graphic 01: a Tile per stream
    room_plan(ds)                       graphic 02: a RoomCard per room
    metric_timeline(ds, room, metric)   graphic 03: series + zone bands + events + now/peak
    room_timelines(ds, room)            graphic 03 for every metric of a room (click on a room card)
    vpd_chart(ds)                       graphic 04: VPD points, curves and bands
"""
import math
from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

from .pipeline import Dataset, TimeLike, window
from .rules import (
    COMFORT_BOX, OK, SMOKE_ALARM, VPD_ZONES, Box, Status, Zone, classify, format_value, humidity_at_vpd,
    status_for, vpd_kpa, worst_level, zones_for,
)

#: Period for the "change" shown on tiles and for the pressure trend.
CHANGE_PERIOD = timedelta(hours=3)
#: Default most points in a chart series. Altair refuses more than 5,000 rows unless told otherwise.
MAX_POINTS = 2000
#: Resampling steps in minutes, tried in order when a series has too many points.
_NICE_STEPS = (2, 5, 10, 15, 30, 60, 120, 180, 360, 720, 1440)

LATEST_COLUMNS = ["room", "room_label", "metric", "metric_label", "time", "value", "value_text",
                  "display_unit", "change_3h", "level", "label", "advice"]
ZONE_COLUMNS = ["label", "y0", "y1", "level", "color", "advice"]


# ---- graphics 01 and 02: live values ----------------------------------------------

@dataclass(frozen=True)
class Tile:
    """One stream's newest reading (graphic 01; also the lines of a room card)."""
    room: str
    room_label: str          # "Office"
    metric: str
    metric_label: str        # "CO₂"
    time: pd.Timestamp
    value: float
    value_text: str          # "1 380", rounded for the screen
    display_unit: str        # "ppm", "°C", "µg/m³"
    change_3h: float | None  # value now minus value 3 hours ago (st.metric's delta)
    status: Status | None    # None: this stream gets no badge (balcony temperature, humidity)

    @property
    def level(self) -> str:
        return self.status.level if self.status else OK


@dataclass(frozen=True)
class RoomCard:
    """One room on the floor plan (graphic 02)."""
    room: str
    label: str
    purpose: str             # "desk work", "outdoor reference"
    outdoor: bool            # the balcony: drawn with a dashed border on the slides
    tiles: tuple[Tile, ...]
    level: str               # the most urgent level of its tiles

    @property
    def alerts(self) -> tuple[Tile, ...]:
        """The readings that get a coloured label on the plan (slide 6: no label means normal)."""
        return tuple(t for t in self.tiles if t.level != OK)


def latest(ds: Dataset, *, alarm: float = SMOKE_ALARM) -> pd.DataFrame:
    """One row per stream, in metadata order, with its newest reading.

    Columns: room, room_label, metric, metric_label, time, value, value_text,
    display_unit, change_3h (NaN without 3 hours of history), level ("ok" |
    "attention" | "act"), label ("" for no badge), advice.
    """
    rows = []
    for room, metric in ds.streams:
        values = ds.series(room, metric)
        if values.empty:
            continue
        when, value = values.index[-1], float(values.iloc[-1])
        before = values.asof(when - CHANGE_PERIOD)
        change = None if pd.isna(before) else value - float(before)
        room_info, metric_info = ds.room(room), ds.metric(metric)
        temperature = None
        if metric == "humidity":
            temperature = ds.series(room, "temperature").asof(when)
            temperature = None if pd.isna(temperature) else float(temperature)
        status = status_for(metric, value, outdoor=room_info["outdoor"], change_3h=change,
                            temperature=temperature, alarm=alarm)
        rows.append({
            "room": room, "room_label": room_info["label"],
            "metric": metric, "metric_label": metric_info["label"],
            "time": when, "value": value, "value_text": format_value(metric, value),
            "display_unit": metric_info["display_unit"],
            "change_3h": math.nan if change is None else change,
            "level": status.level if status else OK,
            "label": status.label if status else "",
            "advice": status.advice if status else "",
        })
    return pd.DataFrame(rows, columns=LATEST_COLUMNS)


def live_tiles(ds: Dataset, *, alarm: float = SMOKE_ALARM) -> list[Tile]:
    """Graphic 01: one Tile per stream (14), in metadata order."""
    return [_tile(row) for row in latest(ds, alarm=alarm).to_dict("records")]


def room_plan(ds: Dataset, *, alarm: float = SMOKE_ALARM) -> list[RoomCard]:
    """Graphic 02: one RoomCard per room, in metadata order, each with its tiles."""
    tiles = live_tiles(ds, alarm=alarm)
    rooms = list(dict.fromkeys(room for room, _ in ds.streams))
    cards = []
    for room in rooms:
        info = ds.room(room)
        mine = tuple(t for t in tiles if t.room == room)
        cards.append(RoomCard(room, info["label"], info["purpose"], bool(info["outdoor"]), mine,
                              worst_level(t.level for t in mine)))
    return cards


def _tile(row: dict) -> Tile:
    status = Status(row["level"], row["label"], row["advice"]) if row["label"] else None
    change = None if pd.isna(row["change_3h"]) else float(row["change_3h"])
    return Tile(row["room"], row["room_label"], row["metric"], row["metric_label"], row["time"],
                float(row["value"]), row["value_text"], row["display_unit"], change, status)


# ---- graphic 03: a metric over time, with zones ------------------------------------

@dataclass(frozen=True)
class Point:
    """One reading picked out on a chart (the newest, the peak, ...)."""
    time: pd.Timestamp
    value: float
    value_text: str
    zone: str | None   # the zone's label, None for a metric without zones
    level: str


@dataclass(frozen=True, eq=False)
class Timeline:
    """Everything one chart of a metric over time needs (graphic 03 and the scenarios).

    series: time, value, zone, level. Resampled to means when the window has
            more than max_points readings (see `resampled`).
    zones:  label, y0, y1, level, color, advice. One row per band, bottom to
            top; open ends are closed just beyond the data, so every band is a
            finite rectangle. Empty for a metric without zones (humidity, pressure,
            balcony temperature).
    events: time, kind, label. The room's labelled moments in the window (events.csv).
    now, peak, low: the newest, highest and lowest raw reading (never resampled).
    """
    room: str
    room_label: str
    metric: str
    metric_label: str
    display_unit: str
    series: pd.DataFrame
    zones: pd.DataFrame
    events: pd.DataFrame
    now: Point | None
    peak: Point | None
    low: Point | None
    resampled: str | None   # e.g. "10min" when the series was averaged, None for raw readings


def metric_timeline(ds: Dataset, room: str, metric: str, *, start: TimeLike | None = None,
                    end: TimeLike | None = None, last: timedelta | None = None,
                    max_points: int | None = MAX_POINTS, alarm: float = SMOKE_ALARM) -> Timeline:
    """Graphic 03: one stream over a time window, with its zones and the room's events.

    The window is the whole Dataset unless start, end or last is given (see
    pipeline.window). `alarm` is the smoke detector's alarm level.
    """
    if (room, metric) not in ds.streams:
        raise ValueError(f"no stream {room}/{metric}; streams are "
                         + ", ".join(f"{r}/{m}" for r, m in ds.streams))
    if start is not None or end is not None or last is not None:
        ds = window(start, end, last=last)(ds)
    return _timeline(ds, room, metric, max_points, alarm)


def room_timelines(ds: Dataset, room: str, *, start: TimeLike | None = None, end: TimeLike | None = None,
                   last: timedelta | None = None, max_points: int | None = MAX_POINTS,
                   alarm: float = SMOKE_ALARM) -> list[Timeline]:
    """A Timeline for each metric of `room`, in metadata order (click on a room card)."""
    metrics = [m for r, m in ds.streams if r == room]
    if not metrics:
        raise ValueError(f"no room {room!r}; rooms are " + ", ".join(dict.fromkeys(r for r, _ in ds.streams)))
    if start is not None or end is not None or last is not None:
        ds = window(start, end, last=last)(ds)
    return [_timeline(ds, room, metric, max_points, alarm) for metric in metrics]


def point_at(ds: Dataset, room: str, metric: str, when: pd.Timestamp, *, alarm: float = SMOKE_ALARM) -> Point:
    """The reading of one stream at `when`, as a Point with its zone."""
    value = float(ds.series(room, metric).loc[when])
    return _point(metric, when, value, zones_for(metric, outdoor=ds.room(room)["outdoor"], alarm=alarm))


def _timeline(ds: Dataset, room: str, metric: str, max_points: int | None, alarm: float) -> Timeline:
    room_info, metric_info = ds.room(room), ds.metric(metric)
    zones = zones_for(metric, outdoor=room_info["outdoor"], alarm=alarm)
    raw = ds.series(room, metric)

    now = peak = low = None
    if not raw.empty:
        now = _point(metric, raw.index[-1], float(raw.iloc[-1]), zones)
        peak = _point(metric, raw.idxmax(), float(raw.max()), zones)
        low = _point(metric, raw.idxmin(), float(raw.min()), zones)

    shown, rule = _downsample(raw, max_points)
    found = [classify(v, zones) for v in shown.to_numpy()]
    series = pd.DataFrame({
        "time": shown.index,
        "value": shown.to_numpy(),
        "zone": [z.label if z else None for z in found],
        "level": [z.level if z else OK for z in found],
    })
    events = ds.events.loc[ds.events["room"] == room, ["time", "kind", "label"]].reset_index(drop=True)
    return Timeline(room, room_info["label"], metric, metric_info["label"], metric_info["display_unit"],
                    series, _zone_bands(zones, raw), events, now, peak, low, rule)


def _point(metric: str, when: pd.Timestamp, value: float, zones: tuple[Zone, ...]) -> Point:
    zone = classify(value, zones)
    return Point(when, value, format_value(metric, value), zone.label if zone else None,
                 zone.level if zone else OK)


def _downsample(raw: pd.Series, max_points: int | None) -> tuple[pd.Series, str | None]:
    """Average `raw` into equal time steps so that it has at most `max_points` points."""
    if max_points is None or len(raw) <= max_points:
        return raw, None
    span_minutes = (raw.index[-1] - raw.index[0]).total_seconds() / 60
    needed = span_minutes / max(max_points - 1, 1)  # bins = floor(span / step) + 1 <= max_points
    step = next((s for s in _NICE_STEPS if s >= needed), math.ceil(needed))
    rule = f"{step}min"
    return raw.resample(rule, origin="start").mean().dropna(), rule


def _zone_bands(zones: tuple[Zone, ...], raw: pd.Series) -> pd.DataFrame:
    if not zones:
        return pd.DataFrame(columns=ZONE_COLUMNS)
    edges = [e for z in zones for e in (z.low, z.high) if math.isfinite(e)]
    data = [] if raw.empty else [float(raw.min()), float(raw.max())]
    bottom, top = min(edges + data), max(edges + data)
    pad = 0.1 * (top - bottom) or 1.0
    rows = [{
        "label": z.label,
        "y0": z.low if math.isfinite(z.low) else bottom - pad,
        "y1": z.high if math.isfinite(z.high) else top + pad,
        "level": z.level, "color": z.color, "advice": z.advice,
    } for z in zones]
    return pd.DataFrame(rows, columns=ZONE_COLUMNS)


# ---- graphic 04: VPD comfort -------------------------------------------------------

@dataclass(frozen=True, eq=False)
class VpdChart:
    """Graphic 04: indoor rooms on a temperature x humidity chart with VPD bands.

    points: room, label, moment ("now" | "boiling"), time, temperature, humidity,
            vpd, vpd_text, zone, level. One "now" row per indoor room, plus the
            kitchen's most humid minute of any boiling in the data, if there was one.
    curves: kpa, label ("0.9 kPa"), temperature, humidity. The band edges as lines.
    bands:  temperature, zone, y0, y1, level, color. Humidity range of each band
            at each temperature: an area chart with y=y0, y2=y1, colour by zone.
    focus:  the room of the "now" point farthest outside the comfortable band
            (the "BEDROOM NOW" panel), None when every room is comfortable.
    """
    points: pd.DataFrame
    curves: pd.DataFrame
    bands: pd.DataFrame
    zones: tuple[Zone, ...]
    comfort_box: Box
    focus: str | None


def vpd_chart(ds: Dataset, at: TimeLike | None = None, *, include_boiling: bool = True,
              temperature_range: tuple[float, float] = (16.0, 30.0), step: float = 0.25) -> VpdChart:
    """Graphic 04: VPD of every indoor room at `at` (default: each room's newest reading).

    `temperature_range` is the x range of the curves and bands; it widens to
    take in every point.
    """
    when = None if at is None else ds.time(at)
    rows = []
    for room in dict.fromkeys(r for r, _ in ds.streams):
        info = ds.room(room)
        temps, hums = ds.series(room, "temperature"), ds.series(room, "humidity")
        if info["outdoor"] or temps.empty or hums.empty:
            continue
        moment = when if when is not None else min(temps.index[-1], hums.index[-1])
        temp, hum = temps.asof(moment), hums.asof(moment)
        if pd.isna(temp) or pd.isna(hum):
            continue
        rows.append(_vpd_row(room, info["label"], "now", moment, float(temp), float(hum)))
    if include_boiling:
        boiling = _boiling_row(ds, when)
        if boiling:
            rows.append(boiling)
    points = pd.DataFrame(rows, columns=["room", "label", "moment", "time", "temperature", "humidity",
                                         "vpd", "vpd_text", "zone", "level"])

    low, high = temperature_range
    if not points.empty:
        low = min(low, math.floor(points["temperature"].min()))
        high = max(high, math.ceil(points["temperature"].max()))
    temperatures = [low + step * k for k in range(int(round((high - low) / step)) + 1)]
    return VpdChart(points, _vpd_curves(temperatures), _vpd_bands(temperatures), VPD_ZONES, COMFORT_BOX,
                    _focus(points))


def _vpd_row(room: str, label: str, moment: str, when: pd.Timestamp, temp: float, hum: float) -> dict:
    kpa = vpd_kpa(temp, hum)
    zone = classify(kpa, VPD_ZONES)
    return {"room": room, "label": label, "moment": moment, "time": when, "temperature": temp,
            "humidity": hum, "vpd": kpa, "vpd_text": f"{kpa:.2f}", "zone": zone.label, "level": zone.level}


def _boiling_row(ds: Dataset, until: pd.Timestamp | None) -> dict | None:
    """The kitchen's most humid minute while boiling (cooking_start "(boil)" to cooking_end + 10 min).

    Takes the most humid of all boilings in the data (up to `until`): usually
    one without the cooker hood, the case slide 12 warns about.
    """
    events = ds.events[ds.events["room"] == "kitchen"]
    starts = events[(events["kind"] == "cooking_start") & events["label"].str.contains("(boil)", regex=False)]
    if until is not None:
        starts = starts[starts["time"] <= until]
    humidity = ds.series("kitchen", "humidity")
    ends = events.loc[events["kind"] == "cooking_end", "time"]
    best = None
    for begin in starts["time"]:
        later = ends[ends > begin]
        finish = (later.iloc[0] if not later.empty else begin + timedelta(minutes=30)) + timedelta(minutes=10)
        during = humidity.loc[begin:finish]
        if not during.empty and (best is None or during.max() > best.max()):
            best = during
    if best is None:
        return None
    moment = best.idxmax()
    temp = ds.series("kitchen", "temperature").asof(moment)
    if pd.isna(temp):
        return None
    return _vpd_row("kitchen", f"{ds.room('kitchen')['label']}, boiling", "boiling", moment,
                    float(temp), float(best.max()))


def _vpd_curves(temperatures: list[float]) -> pd.DataFrame:
    edges = sorted({e for z in VPD_ZONES for e in (z.low, z.high) if math.isfinite(e) and e > 0})
    rows = [{"kpa": kpa, "label": f"{kpa:g} kPa", "temperature": t, "humidity": humidity_at_vpd(t, kpa)}
            for kpa in edges for t in temperatures]
    curves = pd.DataFrame(rows, columns=["kpa", "label", "temperature", "humidity"])
    return curves[curves["humidity"].between(0, 100)].reset_index(drop=True)


def _vpd_bands(temperatures: list[float]) -> pd.DataFrame:
    def clip(rh: float) -> float:
        return min(100.0, max(0.0, rh))

    rows = []
    for t in temperatures:
        for z in VPD_ZONES:  # a higher VPD is a lower humidity, so y0 comes from z.high
            y0 = clip(humidity_at_vpd(t, z.high)) if math.isfinite(z.high) else 0.0
            y1 = clip(humidity_at_vpd(t, z.low))
            rows.append({"temperature": t, "zone": z.label, "y0": y0, "y1": y1, "level": z.level, "color": z.color})
    return pd.DataFrame(rows, columns=["temperature", "zone", "y0", "y1", "level", "color"])


def _focus(points: pd.DataFrame) -> str | None:
    comfortable = next(z for z in VPD_ZONES if z.level == OK)
    best, best_distance = None, 0.0
    for row in points[points["moment"] == "now"].itertuples():
        distance = max(comfortable.low - row.vpd, row.vpd - comfortable.high, 0.0)
        if distance > best_distance:
            best, best_distance = row.room, distance
    return best
