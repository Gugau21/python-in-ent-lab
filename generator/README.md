# How the data generator works

This file explains the generator in `generator/` for someone who has to present it. It is written so that a slide deck can be built from it directly: every section is one idea, and the last section is a suggested slide order with a short script. For options and file formats, see [docs/DATA_GENERATOR.md](../docs/DATA_GENERATOR.md).

## What it does

The generator simulates the sensors of our flat: four rooms (office, bedroom, kitchen, balcony) and 14 sensors, one reading per minute. It writes the readings to files. It does not draw charts or decide what a value means. Other parts of the project read those files.

Nothing is recorded from real sensors. The data is synthetic, but it comes from a small physical model, so the curves behave like real ones: CO₂ rises when people breathe in a closed room and drops when a window opens, a heated flat gets dry in winter, smoke spikes when food burns.

Run it with `python generate.py` (30 days of history) or `python generate.py --live` (history, then a new reading every minute).

## The idea in one picture

Every simulated minute goes through the same four steps:

```
1. plan      who is where, which windows are open, what is on the stove
2. weather   outdoor temperature, humidity, pressure, smog
3. physics   how that changes the air in each room
4. sensors   add noise and rounding, as a real sensor would
        |
        v
      Tick = time + 14 values + any events of that minute
```

Steps 1 to 4 live in `routine.py`, `weather.py`, `house.py` and `stream.py`. Each module has one job and knows nothing about the files.

## The sensors are a generator

`simulate()` in `stream.py` is an infinite Python generator. It yields one `Tick` per simulated minute and never stops on its own. Nothing is computed until the caller asks for the next tick, so a year of data never sits in memory, and the same code runs live.

Small functions turn that stream into other streams:

| Function | What it does |
|---|---|
| `until(ticks, end)` | stops the stream at `end`, so it becomes finite |
| `records(ticks)` | flattens each tick into one dictionary per sensor (the format of `docs/DATA_CONTRACT.md`) |
| `events(ticks)` | keeps only the labelled moments, such as "Window opened" |
| `paced(ticks, live_from, speed)` | hands out ticks at real time speed, for live mode |

`files.py` consumes a stream one tick at a time and appends it to CSV files. `cli.py` wires the pieces together from the command line:

```python
ticks = simulate(start, seed=42, story_days=[story_day])
ticks = paced(ticks, live_from=end) if live else until(ticks, end)
write_dataset(ticks, "generated/")
```

## Step 1: the daily plan (`routine.py`)

Two people live in the flat. One works from home in the office on weekdays. The other commutes and is away during the day.

For every calendar day the planner builds a plan: a list of 1440 entries (one per minute) for where each person is, how open each window is, whether each door is open, the hob power, and whether the hood is on. It draws the plan from habits:

- weekday or weekend routine, with random wake-up, lunch and bedtime;
- the office window is opened now and then, and on about a quarter of weekdays it is forgotten;
- at night the bedroom has the door open, the window tilted, or both shut;
- dinner is fried, boiled or baked, and the hood is on in most cases but not all;
- about one fried dinner in fifteen burns.

The random generator is seeded with the seed and the date, so a date always gets the same plan. The same arguments always give the same data.

Each plan also records events (wake up, window opened, cooking starts, hood on, food burning). They end up in `events.csv`.

## Step 2: the weather (`weather.py`)

The outdoor sensors on the balcony follow a climate typical of southern Poland: frosty and damp in winter, mild in summer. On top of the monthly averages:

- each day has its own temperature offset and smog level, and both carry over partly into the next day, as real weather does;
- in the heating months the evening brings smog, so PM2.5 rises around 20:00 to 22:00;
- on about one day in five a weather front passes. Pressure falls for roughly six hours, bottoms out, then recovers over about fourteen. The wind behind the front cleans some of the smog;
- there is a daily temperature cycle, with the minimum around 03:00 and the maximum around 15:00.

## Step 3: the physics (`house.py`)

Each room is a box of air that is mixed evenly. There are four boxes: office, bedroom, kitchen, and "flat" for the living room, hall and bathroom, which have no sensors but exchange air through open doors. Every minute the model updates four quantities per box.

CO₂. People breathe it out: 13 litres per hour asleep, 18 resting, 24 active. Fresh air takes it away. The room leaks about 0.4 air changes per hour when everything is closed. A fully open window adds 9 air changes per hour, the cooker hood adds 5, and an open door mixes the room with the rest of the flat. This is why a closed bedroom climbs past 2000 ppm overnight and an open window clears it in minutes.

Temperature. Heat leaks outside and into the flat. In the heating season (outdoor temperature below about 13 °C) a radiator switches on when the room is 0.2 °C under the target and off when it is 0.2 °C over, which gives the saw-tooth line in the charts. People and the hob add heat. An open window cools the air quickly, because the walls keep most of their heat.

Humidity. It is simulated as absolute humidity (grams of water per cubic metre) and converted to relative humidity at the end. That is why heating cold winter air makes the flat dry. People, boiling water and frying add moisture, and the walls buffer it. Boiling without the hood is the one thing that pushes the kitchen close to 100 %.

Smoke (kitchen only). Cooking adds a little, frying more, burning food a lot. The hood removes 75 % of what the hob produces. Smoke settles on surfaces and leaves through open windows.

The constants are plausible values, not measurements. They were tuned until the story day matched the numbers on the slides.

## Step 4: the sensors (`stream.py`)

The model gives the true value. A real sensor is not perfect, so `Sensors.read` adds a slow drift plus small random noise and rounds to the sensor's resolution (temperature to 0.01 °C, CO₂ to whole ppm, and so on). CO₂, smoke and PM2.5 never go below zero. The smoke sensor has a small baseline of 0.06, because an optical sensor never reads exactly zero.

The result of the four steps is one `Tick`: the time, 14 values, and the events of that minute.

## The story day

Most days are random. One day, by default the latest day whose 20:00 is inside the generated range, is fixed to replay the four scenarios of the presentation. The schedule of that day is written down in `routine.story()`, so the times are exact. The values are not typed in: they come out of the physics. The numbers match the slides only because the constants were tuned for it.

| Time | Room | What happens | Result in the data |
|---|---|---|---|
| night before | bedroom | door closed, two people asleep | CO₂ above 1000 ppm by midnight, above 2000 before 07:00 |
| 07:30 | bedroom | window opened for 20 minutes | CO₂ about 2100 before, under 1000 within about ten minutes |
| 08:00 to 18:00 | office | one person works, door closed | CO₂ from about 550 to about 1400 at noon |
| 12:00 | office | window open for 10 minutes | CO₂ drops to about 650, then climbs again |
| 18:20 | kitchen | frying starts, food burns from 18:24 | smoke peaks at about 7.1 at 18:34, just under the alarm level of 8.0 |
| 18:36 | kitchen | hood on, window open | smoke back to normal in about ten minutes |
| 16:00 to 22:00 | balcony | smog builds up | PM2.5 reaches 92 at 20:00, in the "Bad" zone |
| evening | balcony | a front arrives | pressure 1003 hPa at 20:00 and falling by more than 3 hPa in three hours |
| daytime | bedroom | heated to about 22 °C | humidity about 31 %, VPD about 1.9 kPa, "too dry" |

To make the live demo end exactly at the slides' "now", run `python generate.py --end 2026-12-20T20:00`.

## What the generator does not do

It does not know about zones, status words or colours. The thresholds for CO₂ (UBA), PM2.5 (GIOŚ) and smoke, and the VPD comfort band, belong to the visualization code. The generator only writes numbers and the events that explain them.

The files it writes are `readings.csv`, `readings_wide.csv`, `events.csv` and `metadata.json`, plus `readings.jsonl` on request. After that, `reader/` loads and checks them, and the visualization code builds the graphics from them.

## Questions the audience may ask

Is the data random? Not fully. A day's plan is drawn at random from habits, then the physics computes the values, then a little sensor noise is added. The same seed and arguments give the same data.

What is a scenario? One fixed day (the story day) with a written schedule, so the four situations from the presentation happen at known times. The other days are ordinary life.

Does a scenario change the generator? No. The generator only knows which day is the story day. The visualization code later finds that day in the data and cuts the four scenarios out of it.

Where do the numbers come from? From the physical model: breathing adds CO₂, air changes remove it, and so on. The constants are tuned, not measured.

Why is there a "Kitchen, boiling" point in the VPD chart? The chart code looks for the kitchen's most humid minute during a boiling event. It is not a separate sensor.

Can it run forever? Yes. The stream is infinite, and `--live` keeps appending a reading every minute.

## Suggested slides

1. What we built. Four rooms, 14 sensors, one reading per minute, synthetic but physical. Output is files, not charts.
2. The pipeline. The four steps (plan, weather, physics, sensors) and the picture above.
3. Generators. `simulate()` is infinite and lazy. Show `until`, `records` and `paced`, and the three lines of `cli.py`.
4. The daily plan. Two people, weekday and weekend habits, seeded randomness.
5. The physics. One room as a box of air. Give the CO₂ example: people in, air changes out.
6. Weather and sensors. Fronts and evening smog, then noise and rounding.
7. The story day. The table above, with the four scenario charts next to it.
8. Where the data goes. The files, then `reader/`, then the visualization.
9. Demo. Run `python generate.py --end 2026-12-20T20:00`, open the dashboard, then try `--live`.

Script for slide 2, as a model of the tone: "Every simulated minute we do four things. We decide what the people in the flat are doing, we compute the weather outside, we update the air in each room, and we read the sensors with a bit of noise. The result is one tick with 14 values. We repeat this as long as someone asks for the next tick."
