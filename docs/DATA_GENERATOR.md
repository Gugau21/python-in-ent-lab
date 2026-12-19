# Smart-home sensor data generator

Simulated readings from the flat in our presentation. **4 rooms, 14 sensors,
one reading per minute**, as much history as you want, and a live mode that
keeps adding new readings. The generator writes files only; reading and
analysing them is up to you.

## 1. Make the data

```bash
python generate.py                     # last 30 days up to now, ~8 s, into generated/
python generate.py --live              # the same, then a new reading every minute, forever
python generate.py --live --speed 60   # live, but one simulated minute per second (demo)
```

The generator uses only the standard library. The data is not in Git
(`generated/` is ignored). Everyone makes their own copy with one command, and
the same seed and arguments always give the same numbers.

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
`python generate.py --end 2026-12-20T20:00` (any date). The last values are then
the ones on slides 5, 6 and 8: PM2.5 about 92 µg/m³, pressure about 1003 hPa
and falling by more than 3 hPa in 3 hours, the heated bedroom at about 31 %
humidity.

## 2. What to know before writing a reader

* `readings.csv` uses the six columns of [DATA_CONTRACT.md](../DATA_CONTRACT.md),
  but it also contains the metrics `co2` (`ppm`), `smoke` (`%obs/m`) and `pm25`
  (`ug/m3`). The current `records.parse_record` accepts only temperature,
  humidity and pressure, so it rejects these rows until a reader handles them.
* `value` is written with the metric's resolution (see the table below);
  `time` is ISO 8601 with the timezone, e.g. `2026-12-17T18:34:00+01:00`.
* In live mode the generator appends to the CSV files every simulated minute
  and flushes after each one. A reader may still catch the last line half
  written.
* `metadata.json` is replaced in one step, so it is never half written.

## 3. What is in the files

| File | One row is | Columns |
|---|---|---|
| `readings.csv` | one reading | `time, room, sensor_id, metric, value, unit` |
| `readings_wide.csv` | one minute | `time` + 14 columns, one per sensor (below) |
| `events.csv` | one labelled moment | `time, room, kind, label` |
| `metadata.json` | | how the data was made (seed, range, story day, arguments) + rooms, metrics, units, streams |
| `readings.jsonl` | one reading | the `readings.csv` rows as JSON Lines (only with `--jsonl`) |

### The 14 sensors (slides 2-3)

| Room | Column | Unit | Decimals | Typical range |
|---|---|---|---|---|
| Office | `office_temperature` | °C (`C` in files) | 2 | 18-22 in winter, up to ~27 in summer |
| | `office_humidity` | % | 1 | 25-45 in winter (heated air is dry), up to ~75 in summer |
| | `office_co2` | ppm | 0 | 430 empty, up to ~1500 after hours of work |
| Bedroom | `bedroom_temperature` | °C | 2 | 17-22 in winter, up to ~27 in summer |
| | `bedroom_humidity` | % | 1 | 25-55 in winter, up to ~80 in summer |
| | `bedroom_co2` | ppm | 0 | up to ~2100 after a night with the door shut |
| Kitchen | `kitchen_temperature` | °C | 2 | 16-22 in winter, up to ~28 in summer |
| | `kitchen_humidity` | % | 1 | 25-100, briefly (boiling pasta without the hood) |
| | `kitchen_co2` | ppm | 0 | 430-1700 |
| | `kitchen_smoke` | % obs/m (`%obs/m` in files) | 2 | ~0.05 clean, up to 7+ when food burns |
| Balcony (outdoor) | `balcony_temperature` | °C | 2 | by season: about -6 to 30 |
| | `balcony_humidity` | % | 1 | 50-100 |
| | `balcony_pressure` | hPa | 1 | 1000-1025, dips when a front passes |
| | `balcony_pm25` | µg/m³ (`ug/m3` in files) | 1 | 3-110, smog on winter evenings |

### Events

`events.csv` records what the simulation did, so you can check what your
analysis finds against what really happened. `kind` is one of:
`window_open`, `window_close`, `cooking_start`, `cooking_end`, `hood_on`,
`hood_off`, `burning`, `wake`, `sleep`, `work_start`, `work_end`, `front`, `smog`.
`label` is short text, e.g. "Hood on, window open".

## 4. The story day: the slides in data

One day in the data (by default the latest day whose 20:00 is in range) replays
exactly what the presentation shows:

| Time | Room | What happens | What the data shows |
|---|---|---|---|
| 23:00 (day before) | bedroom | door closed, lights out, two people asleep | CO₂ > 1000 by midnight, > 2000 before 07:00, ~2100 at 07:30 (slide 10) |
| 07:30 | bedroom | window opened for 20 min | CO₂ back under 1000 in ~10 min, ~530 at 07:50 |
| 08:00-18:00 | office | one person works with the door closed | CO₂ ~550 → ~1400 at noon (slide 11) |
| 12:00-12:10 | office | window open 10 min | CO₂ drops to ~650, then climbs again all afternoon |
| 18:20 | kitchen | frying starts, food burns from 18:24 | smoke crosses 4.0 ~18:31, peak ~7.1 at 18:34: just under the 8.0 alarm level of slide 9 |
| 18:36 | kitchen | hood on, window open | smoke back to normal by ~18:45 |
| 16:00-22:00 | balcony | winter smog builds up | PM2.5 ~30 at 16:00 → 92 at 20:00, still rising (slide 8) |
| evening | balcony | a weather front arrives (passes 22:30) | pressure 1003 hPa at 20:00, down more than 4 hPa in 3 h (slides 5-6) |
| evening | bedroom | heated to 22 °C | humidity ~31 %, VPD ~1.85 kPa (slide 12) |

The tests in `checks/test_generator.py` check every row of this table.

All other days are ordinary life, drawn at random from habits: weekday vs
weekend routine, how often the office window gets opened (sometimes never), door
or window open at night, what's for dinner and whether the hood is on, food
burning now and then (~1 dinner in 15 when frying), smoggy and clean days,
weather fronts every few days, and the seasons (frosty damp winters with heating,
warm summers without). So a month of data has plenty to analyse.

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
rows = records(week)                      # lazily flattened into DATA_CONTRACT.md-style dicts
co2 = (r["value"] for r in rows if r["metric"] == "co2")   # still lazy
print(max(co2))                           # 2076.0
```

| Piece | File | What it does |
|---|---|---|
| `simulate()` | `sensordata/stream.py` | the endless generator: plan + weather + physics + sensor noise, one minute at a time |
| `until`, `records`, `events`, `paced` | `sensordata/stream.py` | stream → stream helpers; `paced` releases ticks in real time for live mode |
| catalogue | `sensordata/catalog.py` | rooms, sensors, units |
| day plans | `sensordata/routine.py` | who is where, windows, cooking, hood; the story day |
| weather | `sensordata/weather.py` | outdoor temperature, humidity, pressure fronts, smog |
| physics | `sensordata/house.py`, `physics.py` | each room is a well-mixed box of air: CO₂, heat and moisture balance, radiators with thermostats, smoke |
| files | `sensordata/files.py` | consumes the stream into the CSV/JSON files |
| command line | `sensordata/cli.py`, `generate.py` | the options above |

The physics is deliberately simple but physically sensible: CO₂ rises with
people and falls with air changes (a window is ~9 air changes per hour);
heating cold outdoor air makes the flat dry in winter; sensors have slow drift
and noise. The constants are tuned so the story day matches the slides.

## 6. Checks

```bash
python -m unittest discover -s checks -p "*.py" -v
```

`checks/test_generator.py` covers the catalogue, determinism, the stream
helpers, plausible values in winter and summer, every story-day scenario, all
output files and the command line.
