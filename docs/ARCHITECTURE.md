# Architecture

The project simulates the sensors of a flat and shows them in a Streamlit dashboard. It has four stages, and each one passes its output to the next:

```
generate.py  →  generated/*.csv  →  reader/  →  viz/  →  app.py + ui/
```

No stage imports from a later one, so each can be tested on its own. Run all tests with `uv run python -m unittest discover -s tests -p "*.py"`.

## 1. Generator (`generator/`, `generate.py`)

It simulates 4 rooms with 14 sensors, one reading per minute, and writes them to `generated/`.

```bash
uv run generate.py                                   # 30 days up to now
uv run generate.py --end 2026-12-20T20:00            # end at the slides' "now"
uv run generate.py --live --speed 60                 # then keep adding one minute per second
```

### Options

| Option | Default | What it does |
|---|---|---|
| `--days 30` | 30 | How many days of history to write. The history runs from `end - days` to `end`. |
| `--end 2026-12-20T20:00` | now | The last moment of history. Fix it for the demo, so "now" on screen is the slides' 20:00. |
| `--seed 42` | 42 | Seed for all random choices. The same seed and options always give the same data; another seed gives another month. |
| `--story auto` | auto | Which day replays the presentation's scenarios. `auto` picks the latest day whose 20:00 is in the history, `none` turns it off, a date like `2026-12-21` picks that day (it may also fall in the live part). |
| `--live` | off | After the history, keep generating new minutes and appending them to the files until Ctrl+C. |
| `--speed 60` | 1 | Live mode only: simulated minutes per real minute. 1 is real time, 30 is one minute every 2 s, 60 one per second. |
| `--every 5` | 1 | Write a reading only every N minutes (1, 2, 5, 10, 15, 30 or 60). The simulation still runs every minute, and events are always written. |
| `--jsonl` | off | Also write `readings.jsonl`. |
| `--out folder` | `generated/` | Where the files go. Existing files there are overwritten. |
| `--utc-offset +01:00` | +01:00 | Timezone of the flat, written into every timestamp. |

Thirty days take about 4 seconds: 43,200 rows in `readings_wide.csv` and 604,800 in `readings.csv`.

### How it works

The generator is built on Python generators. A function with `yield` in its body does not run when called: it returns a generator object, and its code runs only when someone asks for the next value with `next()` (a `for` loop does this). At each `yield` the function pauses with all its local variables kept, and the next `next()` continues from there.

[simulate](../generator/stream.py#L94) is such a function with an endless loop. Each request runs one more simulated minute and yields a `Tick`: the time, 14 sensor values and the events of that minute. Because it only works when asked, an endless stream is fine. Small functions in `stream.py` take a stream and return a stream, so they chain:

```python
ticks = simulate(start, seed=42)   # endless: one Tick per minute
ticks = until(ticks, end)          # stops before `end`
for record in records(ticks):      # one dictionary per sensor value
    ...
```

When the loop asks for a record, `records` asks `until` for a tick, `until` asks `simulate`, and `simulate` computes one minute. About one tick is in memory at a time, so a month never sits in memory.

Each minute, `simulate` does four steps:

```python
plan = planner.plan(day)            # routine.py: who is where, which windows are open, what is on the stove
out = weather.at(i)                 # weather.py: the weather on the balcony this minute
house.step(plan, minute, out, ...)  # house.py: the air in every room, one minute forward
values = sensors.read(...)          # stream.py: noise and rounding, as a real sensor would
yield Tick(now, values, events)
```

`catalog.py` lists what exists: 4 rooms, 6 metrics with units and decimals, and the 14 streams `(room, metric)` with column names like `office_co2`. Every other module takes rooms and units from here.

`routine.py` makes a plan for each day. Two people live in the flat: `a` works from home in the office on weekdays, `b` commutes. A plan is a set of lists with 1440 entries, one per minute: where each person is and what they do (sleep, rest, active), how open each window is, whether doors are open, the hob, frying, boiling, burning and the hood. Plans are drawn from habits with random spread: `_t(rng, "06:45", 15)` means waking around 06:45, give or take 15 minutes. Dinner is fried with probability 0.4, boiled with 0.35 and baked with 0.25. The hood goes on at once in 55% of dinners, later in 15%, otherwise never. Frying burns in 7% of cases, and then the hood always goes on. On a quarter of days the office window stays shut all day; on the others it is opened each hour with probability 0.3. The planner carries last night into the morning: until people wake, the bedroom stays as it was left in the evening.

`weather.py` follows a southern Polish climate, from a table of monthly means for temperature, humidity and PM2.5. Each day gets a random temperature anomaly and smog level that keep part of yesterday's value (`0.7 * prev + noise`), so warm or smoggy days come in runs. Pressure is 1015 hPa plus two slow waves and a twice-daily tide. On about one day in five a weather front passes: pressure falls by 6 to 18 hPa, the air gets damp and cooler, and the wind clears the smog. PM2.5 peaks with morning traffic around 08:00 and with evening heating around 22:00.

`house.py` treats each room as one evenly mixed box of air. A fourth box, `flat` (70 m³), stands for the living room, hall and bathroom, which have no sensors but exchange air with the rooms through the doors. Each minute it adds the sources (people breathe out CO₂, water and heat; the hob heats; boiling and frying give steam; frying and burning give smoke) and removes what leaves with the air: leaks through the walls, an open window (9 air changes per hour), the hood (5 per hour, and it catches 75% of steam and smoke at the hob). Radiators follow a thermostat with 0.2 °C hysteresis, which gives the saw-tooth temperature line. Humidity is kept as absolute humidity, so heating cold winter air makes the flat dry by itself. The constants are plausible, not measured; they were tuned until the story day matched the slides.

`stream.py` reads the sensors: it turns the boxes into 14 true values, adds a slow drift and small noise, keeps values in range and rounds them to the sensor's resolution. Before the first tick, `simulate` runs the flat silently for 24 to 48 hours, so the data starts in a lived-in state.

The story day uses a fixed plan instead of a random one: the bedroom window opens at 07:30 after a night with the door shut, the office is aired for 10 minutes at noon, frying burns at 18:24, and the hood and kitchen window go on at 18:36. Its weather is adjusted so that 20:00 shows PM2.5 of about 92 and pressure of about 1003 hPa with a front arriving. The room values still come from the physics.

`cli.py` puts it together: `simulate`, then `until(end)` for plain history or `paced` for `--live` (it passes the history at once, then sleeps between minutes). `files.py` writes `metadata.json` first, in one atomic step, then takes the ticks one by one and appends rows to the files. In live mode it flushes after every minute so readers see new rows at once.

Each part has its own random generator with its own seed (`seed:plan:date`, `seed:weather`, `seed:sensors`), which is why the same options always give the same data. A date's plan depends only on the seed and the date. Sensor noise and the slow weather waves count from the start, so the same date with a different `--days` keeps its routine but gets slightly different numbers.

Gives stage 2 these files:

| File | Contents |
|---|---|
| `readings.csv` | one reading per row: `time, room, sensor_id, metric, value, unit` |
| `readings_wide.csv` | one minute per row: `time` and 14 columns like `office_co2` |
| `events.csv` | labelled moments: `time, room, kind, label` ("Window opened", "Food burning!") |
| `metadata.json` | seed, time range, `story_day`, `live_from`, and the rooms, metrics and units |

## 2. Readers (`reader/`)

They read the generator's files and check every row: the time must have a timezone, the value must be a number, the unit must match the metric. The first bad row stops the reader with `BadDataError`, naming the file and line. A half-written last line (live mode) is skipped and picked up on the next read. Every file format gives the same records in file order.

Gives stage 3:

| Function | Returns |
|---|---|
| `read_readings(path)` | all readings of any readings file as a list of dicts (`iter_readings` is the lazy version) |
| `read_events_csv(path)` | all events as a list of dicts |
| `read_metadata_json(path)` | `metadata.json` as a dict |
| `read_new_readings(path, position)`, `read_new_events_csv(path, position)` | live mode: only the rows added since `position`, plus the new position |
| `BadDataError` | the error for a bad row or a rewritten file |

A record looks like `{"time": "2026-12-20T18:34:00+01:00", "room": "kitchen", "sensor_id": "station-kitchen", "metric": "smoke", "value": 7.12, "unit": "%obs/m"}`.

## 3. Visualization data (`viz/`)

It turns the records into pandas DataFrames and works out what each graphic needs: the newest values, their warning level (ok, attention, act) by the zones from slide 7, time series with zone bands, and the VPD comfort chart. It returns data only and never imports Streamlit.

Loading is a chain of small steps: `load → to_frames → clean`. In live mode `refresh` reads only the new rows, about 10 ms instead of 2 s for a full reload.

Gives stage 4:

| Function | Returns |
|---|---|
| `build_dataset(folder)` | a `Dataset`: readings and events as DataFrames, plus metadata |
| `refresh(ds)` | the same `Dataset` plus the rows written since it was read |
| `live_tiles(ds)` | 14 tiles: newest value, unit, status badge |
| `room_plan(ds)` | 4 room cards with their tiles and alerts |
| `metric_timeline(ds, room, metric, last=...)` | one series with zones, events, now, peak and low |
| `vpd_chart(ds)` | VPD points per room, curves and comfort bands |
| `story_scenarios(ds)` | the four story-day scenarios of slides 8 to 11 |
| `LEVEL_COLORS`, `format_value` | slide colours per level, values rounded like the slides |

## 4. Streamlit app (`app.py`, `ui/`)

It shows the data on four pages: live tiles, room floor plan, metric over time and VPD comfort. The pages only lay out what `viz` returns.

```bash
uv run streamlit run app.py
```

`ui/common.py` loads the data once for all browser tabs and calls `refresh` when the readings file changes. In live mode each page re-runs on its own, at the speed the generator writes.

This is the last stage, so it gives nothing on; the user sees it in the browser.
