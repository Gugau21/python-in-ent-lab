# Smart-home sensor data: how to get it and how to use it

This is the data side of our project: simulated readings from the flat in our
presentation. **4 rooms, 14 sensors, one reading per minute**, as much history
as you want, and a live mode that keeps adding new readings.

If you build the dashboard or the charts, you need three things from this page:
[make the data](#1-make-the-data), [read it](#2-read-it-in-python--streamlit),
and [what is in it](#3-what-is-in-the-files).

## 1. Make the data

```bash
uv run generate.py                  # last 30 days up to now, ~8 s, into generated/
uv run generate.py --live           # the same, then a new reading every minute, forever
uv run generate.py --live --speed 60   # live, but one simulated minute per second (demo)
```

The data is not in Git (`generated/` is ignored). Everyone makes their own copy
with one command, and the same seed and arguments always give the same numbers.

| Option | Default | Meaning |
|---|---|---|
| `--days 30` | 30 | days of history |
| `--end 2026-12-20T20:00` | now | last moment of history |
| `--every 5` | 1 | minutes between readings in the files (1, 2, 5, 10, 15, 30, 60) |
| `--seed 42` | 42 | another seed gives another month |
| `--story auto` | auto | which day replays the presentation's scenarios (see [section 4](#4-the-story-day-the-slides-in-data)); `none` or a date |
| `--live` | off | after the history, keep generating in real time (Ctrl+C stops) |
| `--speed 60` | 1 | live mode: simulated time per real time |
| `--jsonl` | off | also write `readings.jsonl` |
| `--out folder` | `generated/` | where the files go |
| `--utc-offset +01:00` | +01:00 | timezone of the flat |

Rough sizes: 30 days at one reading per minute is 43,200 rows in
`readings_wide.csv` (4.5 MB) and 604,800 rows in `readings.csv` (40 MB).
`--days 365 --every 5` is a whole year in about a minute.

**For the presentation demo**, end the history at the slides' "now":
`uv run generate.py --end 2026-12-20T20:00` (any date). The last values are then
the ones on slides 5, 6 and 8: PM2.5 in the red "Bad" zone, pressure about
1003 hPa and falling quickly, the heated bedroom too dry.

## 2. Read it in Python / Streamlit

`sensordata.load` returns pandas DataFrames. You don't need to parse anything yourself.

```python
from sensordata import load

wide = load.wide()        # index: time; columns: office_temperature, ..., balcony_pm25
now = load.latest()       # one row per sensor: value, unit, min/max of last 24 h, status, level, advice
events = load.events()    # time, room, kind, label: "Window opened", "Food burning!", ...
vpd_now = load.latest_vpd()   # VPD (kPa) per indoor room with status
long = load.readings()    # the DATA_CONTRACT.md format: one reading per row
meta = load.metadata()    # seed, date range, story day, rooms, units and all zones
```

Useful helpers:

```python
wide = load.with_vpd(wide)              # adds office_vpd, bedroom_vpd, kitchen_vpd (kPa)
change = load.pressure_change_3h(wide)  # barometer: hPa change over 3 hours
load.status("co2", 1380)                # {'status': 'Ventilate', 'level': 'warn', 'advice': 'Open window soon'}
load.status("pressure_change_3h", -4.2) # {'status': 'Falling quickly', 'level': 'warn', 'advice': 'Rain likely'}
```

The zones themselves (for chart bands) are in `sensordata.catalog`:

```python
from sensordata.catalog import ZONES, METRICS, ROOMS, SMOKE_ALARM

for zone in ZONES["co2"]:            # Fine / Ventilate / Unacceptable
    print(zone.low, zone.high, zone.label, zone.level)
METRICS["pm25"].display_unit         # 'µg/m³'
```

A minimal Streamlit page (Streamlit and Plotly are not dependencies of this
PR; add them with `uv add streamlit plotly` in your branch):

```python
import pandas as pd
import plotly.express as px
import streamlit as st
from sensordata import load

@st.cache_data(ttl=30)          # re-read every 30 s: picks up live data
def data():
    return load.wide(), load.latest(), load.events()

wide, now, events = data()

cols = st.columns(4)
for i, row in now.iterrows():
    cols[i % 4].metric(f"{row.column}", f"{row.value} {row.display_unit}", row.status or "")

day = wide[wide.index > wide.index[-1] - pd.Timedelta("24h")]
fig = px.line(day, y="office_co2")
for zone in load.metadata()["zones"]["co2"]:
    fig.add_hrect(y0=zone["low"], y1=zone["high"] or 2500, opacity=0.1, line_width=0)
st.plotly_chart(fig)
```

In live mode the generator appends to the files every minute (or faster with
`--speed`). Just re-read them: `load.wide()` drops a half-written last line, and
`latest.json` is replaced atomically, so a reader never sees half a file.

## 3. What is in the files

| File | One row is | Columns |
|---|---|---|
| `readings_wide.csv` | one minute | `time` + 14 columns, one per sensor (below). **Use this for charts.** |
| `readings.csv` | one reading | `time, room, sensor_id, metric, value, unit` ([DATA_CONTRACT.md](../DATA_CONTRACT.md)) |
| `events.csv` | one labelled moment | `time, room, kind, label` |
| `latest.json` | | newest value of every sensor with status word, 24 h min/max, 3 h pressure change, VPD |
| `metadata.json` | | how the data was made + rooms, metrics, units, zones |

`time` is ISO 8601 with the timezone, e.g. `2026-12-17T18:34:00+01:00`.

### The 14 sensors (slides 2-3)

| Room | Column | Unit | Typical range |
|---|---|---|---|
| Office | `office_temperature` | °C | 18-22 in winter, up to ~27 in summer |
| | `office_humidity` | % | 25-45 in winter (heated air is dry), up to ~75 in summer |
| | `office_co2` | ppm | 430 empty, up to ~1500 after hours of work |
| Bedroom | `bedroom_temperature` | °C | 17-22 in winter, up to ~27 in summer |
| | `bedroom_humidity` | % | 25-55 in winter, up to ~80 in summer |
| | `bedroom_co2` | ppm | up to ~2100 after a night with the door shut |
| Kitchen | `kitchen_temperature` | °C | 16-22 in winter, up to ~28 in summer |
| | `kitchen_humidity` | % | 25-100, briefly (boiling pasta without the hood) |
| | `kitchen_co2` | ppm | 430-1700 |
| | `kitchen_smoke` | % obs/m (`%obs/m` in files) | ~0.05 clean, up to 7+ when food burns |
| Balcony (outdoor) | `balcony_temperature` | °C | by season: about -6 to 30 |
| | `balcony_humidity` | % | 50-100 |
| | `balcony_pressure` | hPa | 1000-1025, dips when a front passes |
| | `balcony_pm25` | µg/m³ (`ug/m3` in files) | 3-110, smog on winter evenings |

### Events

`events.csv` lets you annotate charts like slides 9-11. `kind` is one of:
`window_open`, `window_close`, `cooking_start`, `cooking_end`, `hood_on`,
`hood_off`, `burning`, `wake`, `sleep`, `work_start`, `work_end`, `front`, `smog`.
`label` is short text for the chart, e.g. "Hood on, window open".

### Zones and status words (slides 5, 7, 12)

| Metric | Zones (level) | Source |
|---|---|---|
| CO₂ | < 1000 Fine (ok) · 1000-2000 Ventilate (warn) · ≥ 2000 Unacceptable (act) | UBA indoor guide values |
| PM2.5 | 0-13 Very good · 13-35 Good · 35-55 Moderate · 55-75 Sufficient · 75-110 Bad · > 110 Very bad | Polish air quality index (GIOŚ) |
| Smoke | < 4.0 Normal · 4.0-8.0 Warning · ≥ 8.0 Alarm | example alarm level 8.0, warning from half of it |
| Humidity (indoor) | < 30 Air too dry · 30-60 Comfortable · > 60 Too damp | |
| Temperature (indoor) | < 18 Too cold · 18-25 Comfortable · > 25 Too warm | |
| VPD | < 0.9 Too damp · 0.9-1.8 Comfortable · > 1.8 Too dry (kPa) | slide 12 |
| Pressure change in 3 h | ≤ -3 Falling quickly ("Rain likely") · -3 to -1 Falling · ±1 Steady · 1-3 Rising · ≥ 3 Rising quickly | barometer |

`level` is `ok`, `warn` ("needs attention"), `act` ("act now") or `info`: use it
for the tile colour, so the colours mean the same everywhere.

## 4. The story day: the slides in data

One day in the data (by default the latest day whose 20:00 is in range) replays
exactly what the presentation shows, so the charts we promised have something to show:

| Time | Room | What happens | What the data shows |
|---|---|---|---|
| 23:00 (day before) | bedroom | door closed, lights out, two people asleep | CO₂ > 1000 by midnight, > 2000 before 07:00, ~2100 at 07:30 (slide 10) |
| 07:30 | bedroom | window opened for 20 min | CO₂ back under 1000 in ~10 min, ~530 at 07:50 |
| 08:00-18:00 | office | one person works with the door closed | CO₂ ~550 → ~1400 at noon (slide 11) |
| 12:00-12:10 | office | window open 10 min | CO₂ drops to ~650, then climbs again all afternoon |
| 18:20 | kitchen | frying starts, food burns from 18:24 | smoke crosses 4.0 (warning) ~18:31, peak ~7.1 at 18:34: just under the 8.0 alarm (slide 9) |
| 18:36 | kitchen | hood on, window open | smoke back to normal by ~18:45 |
| 16:00-22:00 | balcony | winter smog builds up | PM2.5 ~30 at 16:00 → 92 at 20:00 ("Bad"), still rising (slide 8) |
| evening | balcony | a weather front arrives (passes 22:30) | pressure 1003 hPa at 20:00, falling > 4 hPa in 3 h: "Rain likely" (slides 5-6) |
| evening | bedroom | heated to 22 °C | humidity ~31 %, VPD ~1.85 kPa: "Too dry" (slide 12) |

The tests in `checks/test_generator.py` check every row of this table.

All other days are ordinary life, drawn at random from habits: weekday vs
weekend routine, how often the office window gets opened (sometimes never), door
or window open at night, what's for dinner and whether the hood is on, food
burning now and then (~1 dinner in 15 when frying), smoggy and clean days,
weather fronts every few days, and the seasons (frosty damp winters with heating,
warm summers without). So a month of data has many threshold crossings to find.

## 5. How it works (for the professor: generators and functional style)

The sensors are an **infinite Python generator**. Nothing is computed until
someone asks for the next minute, so a year of data never sits in memory, and the
same stream runs live forever.

```python
from datetime import datetime, timedelta, timezone
from itertools import islice
from sensordata import simulate, until, records, events

start = datetime(2026, 12, 1, tzinfo=timezone(timedelta(hours=1)))

ticks = simulate(start, seed=42)          # infinite: one Tick per minute (14 values + events)
next(ticks).values["office_co2"]          # 770.0
week = until(ticks, start + timedelta(days=7))   # finite: stops before `end`
rows = records(week)                      # lazily flattened into DATA_CONTRACT.md dicts
co2 = (r["value"] for r in rows if r["metric"] == "co2")   # still lazy
print(max(co2))                           # 2076.0
```

| Piece | File | What it does |
|---|---|---|
| `simulate()` | `sensordata/stream.py` | the endless generator: plan + weather + physics + sensor noise, one minute at a time |
| `until`, `records`, `events`, `paced` | `sensordata/stream.py` | stream → stream helpers; `paced` releases ticks in real time for live mode |
| catalogue | `sensordata/catalog.py` | rooms, sensors, units, zones: one place for all thresholds |
| day plans | `sensordata/routine.py` | who is where, windows, cooking, hood; the story day |
| weather | `sensordata/weather.py` | outdoor temperature, humidity, pressure fronts, smog |
| physics | `sensordata/house.py`, `physics.py` | each room is a well-mixed box of air: CO₂, heat and moisture balance, radiators with thermostats, smoke |
| files | `sensordata/files.py` | consumes the stream into the CSV/JSON files |
| loader | `sensordata/load.py` | pandas readers for the dashboard |

The physics is deliberately simple but physically sensible: CO₂ rises with
people and falls with air changes (a window is ~9 air changes per hour);
heating cold outdoor air makes the flat dry in winter; sensors have slow drift
and noise. The constants are tuned so the story day matches the slides.

## 6. Checks

```bash
uv run python -m unittest discover -s checks -p "*.py" -v
```

`checks/test_generator.py` covers the catalogue, determinism, the stream
helpers, plausible values in winter and summer, every story-day scenario, all
output files, the pandas loader and the command line.
