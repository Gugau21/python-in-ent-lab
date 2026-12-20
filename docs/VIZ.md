# viz/: data for the Streamlit page

`viz/` sits between the readers and the Streamlit UI (`app.py` + `ui/`):

```
generated/*.csv  →  reader/  →  viz/  →  ui/ + app.py (Streamlit)
```

It reads the files with the readers ([DATA_CONTRACT.md](DATA_CONTRACT.md)) and
returns **data only**: pandas DataFrames and small frozen dataclasses. It draws
nothing and never imports Streamlit, so `app.py` and `ui/` need no data logic:
they pick chart types, colours and layout. Everything here is tested in
`tests/test_viz.py`.

```python
from datetime import timedelta
from viz import build_dataset, live_tiles, room_plan, metric_timeline, room_timelines, vpd_chart, story_scenarios

ds = build_dataset("generated")
tiles = live_tiles(ds)                                              # graphic 01
rooms = room_plan(ds)                                               # graphic 02
pm25 = metric_timeline(ds, "balcony", "pm25", last=timedelta(days=1))   # graphic 03
vpd = vpd_chart(ds)                                                 # graphic 04
scenarios = story_scenarios(ds)                                     # slides 8-11
```

## 1. The pipeline

Each step is a function that takes the output of the step before
(`viz/pipeline.py`). `pipe(x, f, g)` is `g(f(x))`.

```python
ds = pipe("generated", load, to_frames, clean)          # what build_dataset does
day = pipe(ds, window(last=timedelta(hours=24)))        # keep a stretch of time
tiles = pipe("generated", load, to_frames, clean, live_tiles)
```

| Stage | In → out | What it does |
|---|---|---|
| `load(folder)` | folder → `RawData` | reads `readings_wide.csv` (else `readings.csv`, else `readings.jsonl`), `events.csv` and `metadata.json` with the readers |
| `to_frames(raw)` | `RawData` → `Dataset` | records → DataFrames; times become tz-aware in the flat's offset (18:34 in the file is 18:34 here) |
| `clean(ds)` | `Dataset` → `Dataset` | sorts by time, drops duplicate readings of a stream at one time (keeps the last) |
| `window(start, end, last=)` | `Dataset` → `Dataset` | keeps `start <= time <= end`; `end` defaults to the newest reading, `last` is a `timedelta`; naive times are local |

A `Dataset` has:

| Attribute | Contents |
|---|---|
| `readings` | DataFrame `time, room, sensor_id, metric, value, unit` |
| `events` | DataFrame `time, room, kind, label` |
| `metadata` | `metadata.json` as a dict |
| `tz`, `first`, `last`, `story_day` | the flat's timezone, the first and newest reading time, the scenario day |
| `streams` | `[("office", "temperature"), ...]` in metadata order |
| `series(room, metric)` | a pandas Series of values indexed by time |
| `room(key)`, `metric(key)` | labels from metadata: `label`, `purpose`, `outdoor`, `display_unit` |

A bad row in a file raises `reader.BadDataError`, and missing files raise
`FileNotFoundError`. Show the message; don't hide it.

**Caching.** A month of data takes about 3 s to load (the readers take most of
that), and every graphic after that takes about 0.15 s in total. Cache the
dataset; a `ttl` picks up new rows in live mode (`generate.py --live`):

```python
@st.cache_data(ttl=60)
def dataset(folder: str):
    return build_dataset(folder)
```

## 2. Levels, zones and colours (`viz/rules.py`)

Every badge, band and point has a **level**: `"ok"`, `"attention"` ("Needs
attention", amber) or `"act"` ("Act now", red). `LEVEL_COLORS[level]` gives the
slide colours: `accent` (the tile's side bar), `background` and `text` (the badge).

| Metric | Badge from | Zones (slide 7) |
|---|---|---|
| PM2.5 | zone | GIOŚ: Very good 0–13, Good –35 (ok); Moderate –55, Sufficient –75 (attention); Bad –110, Very bad (act) |
| CO₂ | zone | UBA: Fine <1000 (ok); Ventilate –2000 (attention); Unacceptable (act) |
| Smoke | zone | Normal < half the alarm level; Warning; Alarm ≥ alarm level (`SMOKE_ALARM = 8.0`, pass `alarm=` to change it) |
| Indoor temperature | zone | Too cold <18 °C, Comfortable, Too warm ≥26 °C (our choice, not on the slides) |
| Indoor humidity | VPD of the room | "Air too dry" above 1.8 kPa, "Air too damp" below 0.9 kPa, so the badge agrees with graphic 04 |
| Pressure | change in 3 h | "Falling quickly" / "Rain likely" at −3 hPa or more (our choice) |
| Balcony temperature, humidity | none | an outdoor reference: no badge |

`format_value(metric, value)` rounds a value the way the slides do (`"22.6"`,
`"1 380"`, with a narrow no-break space as the thousands separator).

## 3. Graphic 01: live tiles

`live_tiles(ds)` returns 14 `Tile`s in metadata order:

| Field | Example |
|---|---|
| `room_label`, `metric_label` | `"Office"`, `"CO₂"` |
| `value`, `value_text`, `display_unit` | `1380.0`, `"1 380"`, `"ppm"` |
| `time` | the reading's time |
| `change_3h` | value now minus 3 hours ago, or `None` (good for `st.metric(delta=...)`) |
| `status` | `Status(level, label, advice)`, e.g. `("act", "Bad", "Stay inside")`; `None` = no badge |
| `level` | `status.level`, or `"ok"` when there is no status |

The slide's badge text is `label`, plus `" · " + advice` when there is advice.
`latest(ds)` gives the same data as one DataFrame (`change_3h` is NaN where the
tiles have `None`, and `label` is `""` where they have no status).

## 4. Graphic 02: room plan

`room_plan(ds)` returns 4 `RoomCard`s (office, bedroom, kitchen, balcony):
`label`, `purpose`, `outdoor` (draw the balcony dashed), `tiles` (its readings),
`level` (the worst of its tiles) and `alerts` (the tiles that get a coloured
label; slide 6 says "no label means normal"). For the click-through to time
charts, use `room_timelines(ds, room, last=...)`.

## 5. Graphic 03: a metric over time

`metric_timeline(ds, room, metric, start=, end=, last=, max_points=2000)` returns a `Timeline`:

| Field | Contents |
|---|---|
| `series` | DataFrame `time, value, zone, level` |
| `zones` | DataFrame `label, y0, y1, level, color, advice`: one finite rectangle per band (the open bottom and top bands end just past the data); empty for humidity, pressure and balcony temperature |
| `events` | DataFrame `time, kind, label` for the room in the window: vertical rules and annotations |
| `now`, `peak`, `low` | `Point(time, value, value_text, zone, level)`, always from raw readings |
| `resampled` | `None`, or e.g. `"30min"` when the series was averaged to stay under `max_points` |

Altair refuses more than 5,000 rows by default, so longer windows are averaged
into equal steps. `peak` still comes from the raw minute data, so a short smoke
peak is never lost. A month of kitchen smoke becomes 1,440 points at
`"30min"`, and its `peak` is still 7.19 at 18:34.

A minimal Altair sketch (one function serves graphic 03 and all four scenarios):

```python
import altair as alt

def zone_chart(tl):
    bands = alt.Chart(tl.zones).mark_rect(opacity=0.9).encode(
        y="y0:Q", y2="y1:Q", color=alt.Color("color:N", scale=None))   # spans the full width
    line = alt.Chart(tl.series).mark_line(color="#13212b").encode(x="time:T", y="value:Q")
    rules = alt.Chart(tl.events).mark_rule(strokeDash=[4, 3]).encode(x="time:T", tooltip="label")
    return bands + line + rules
```

Times are tz-aware in the flat's offset. Vega-Lite shows times in the
viewer's timezone; to always show flat time, drop the offset first with
`df.assign(time=df["time"].dt.tz_localize(None))`.

## 6. Graphic 04: VPD comfort

`vpd_chart(ds, at=None, include_boiling=True)` returns a `VpdChart`:

| Field | Contents |
|---|---|
| `points` | DataFrame `room, label, moment, time, temperature, humidity, vpd, vpd_text, zone, level`: one `"now"` row per indoor room, plus a `"boiling"` row ("Kitchen, boiling"), the kitchen's most humid minute while boiling in the data |
| `curves` | DataFrame `kpa, label, temperature, humidity`: the 0.9 and 1.8 kPa lines |
| `bands` | DataFrame `temperature, zone, y0, y1, level, color`: an area chart with `y="y0", y2="y1"`, coloured by zone |
| `comfort_box` | `Box(20, 24, 40, 60)`: the dashed rectangle (°C, %) |
| `focus` | the room for the "BEDROOM NOW" panel (farthest outside the comfortable band), `None` if all are comfortable |

## 7. Scenarios (slides 8–11)

`story_scenarios(ds)` returns the four scenarios of `metadata["story_day"]` in
slide order, keyed `smog`, `smoke`, `bedroom_co2`, `office_co2`. The list is
empty without a story day (`generate.py --story none`), and a scenario whose
time window is not in the data is left out.

| Field | Example (scenario 2) |
|---|---|
| `kicker`, `title` | `"SCENARIO 2 · KITCHEN · SMOKE DENSITY"`, `"Smoky cooking almost set off the alarm"` |
| `timeline` | a `Timeline` for the scenario's window (18:00–19:00) |
| `headline_caption`, `headline` | `"PEAK, 18:34"`, `Point(value_text="7.2", ...)` |
| `badge`, `badge_level` | `"90 % of the alarm level"`, `"attention"` |
| `shows` | `"Smoke crossed into the warning band 11 minutes after frying began and stopped 0.8 below the alarm line."` (written from the data) |
| `todo`, `source_note` | `"Open window; cooker hood on"`, the footnote |
| `events` | the moments the slide annotates ("Frying starts", "Hood on, window open") |
| `marks` | `Mark(time, value, label, level)`: points to highlight ("Peak 7.2") |
| `thresholds` | horizontal lines: `((8.0, "Alarm level 8.0"),)` |

Scenario 4 has no "if the window had stayed shut" line: that line is not in the
data.

## 8. A page skeleton

```python
import streamlit as st
from viz import build_dataset, live_tiles, room_plan


@st.cache_data(ttl=60)
def dataset(folder: str):
    return build_dataset(folder)


ds = dataset("generated")
for column, tile in zip(st.columns(3) * 5, live_tiles(ds)):
    with column:
        st.metric(f"{tile.metric_label} · {tile.room_label}", f"{tile.value_text} {tile.display_unit}",
                  delta=None if tile.change_3h is None else round(tile.change_3h, 1), delta_color="off")
        if tile.status:
            st.caption(" · ".join(filter(None, (tile.status.label, tile.status.advice))))

for column, card in zip(st.columns(4), room_plan(ds)):
    with column.container(border=True):
        st.subheader(card.label)
        for tile in card.tiles:
            st.write(f"{tile.metric_label} {tile.value_text} {tile.display_unit}")
        for tile in card.alerts:
            st.badge(tile.status.advice or tile.status.label,
                     color="red" if tile.level == "act" else "orange")
```
