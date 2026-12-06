# Home Scenarios Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Model a flat (rooms and sensors as classes), generate readings from event-driven stories, and show them on a Scenarios page and a Live replay page.

**Architecture:** `home.py` holds the physical model, stepped once per simulated minute. `scenarios.py` drives the rooms with timed events and produces contract records. `simulate.py` writes static scenario files (A) or replays one into a growing file (B). The Streamlit app becomes multipage, with shared chart code.

**Tech Stack:** Python 3.12+, uv, Streamlit, Plotly, unittest, ruff, ty.

**Spec:** `docs/superpowers/specs/2026-12-06-home-scenarios-design.md`

## Global Constraints
- Branch `feature/streamlit-dashboard` (PR #2). No Claude attribution in commits or the PR.
- `uv run python -m unittest discover -s checks -p "*.py"`: the 79 existing checks keep passing.
- `uv run ruff check .` and `uv run ty check` pass.
- New units, exactly: `co2: "ppm"`, `smoke: "% obs/m"`, `pm25: "µg/m³"`.
- Every generated reading passes `records.parse_record` unchanged.
- One metric per y-axis; colours follow the validated palette already used in `dashboard.py`.

## Review Focus
- A live file read mid-append (half a line) must not blank the page: keep the last good data. (Already handled in `read_latest`; Task 5 keeps it and tests the loader.)
- A scenario whose events file is missing (a hand-made CSV in `output/live/`) still renders, just without markers. Task 4 test.
- Restarting a live replay with `--reset` truncates the file; it must not append a second copy of the day. Task 4 test.
- Physics must stay in physical limits whatever the event mix (CO2 ≥ outdoor, humidity 0–100, smoke ≥ 0). Task 2 test.
- Two scenarios in one comparison must share the same clock span, so overlaying them aligns. Task 3 test.

---

### Task 1: Extend the data contract

**Files:** Modify `records.py` (`UNITS`), `DATA_CONTRACT.md` (metric table); Test: `checks/test_home.py`

**Interfaces:** Produces `records.UNITS` with six metrics.

- [ ] Write `test_new_metrics_accepted`: `parse_record` accepts `co2/ppm`, `smoke/% obs/m`, `pm25/µg/m³`; `test_new_metric_wrong_unit_rejected`: `co2` with `%` raises `ValueError`.
- [ ] Run `uv run python -m unittest checks.test_home -v` → FAIL.
- [ ] Add the three entries to `UNITS`; update the contract table.
- [ ] Run the full suite → 79 + new tests pass. Commit.

### Task 2: Home model

**Files:** Create `home.py`; Test: `checks/test_home.py`

**Interfaces (produces):**
- `Sensor(sensor_id: str, metric: str)`, a frozen dataclass; `.unit` property from `UNITS`.
- `Outdoor(temperature: float, humidity: float, pressure: float = 1013.0, pm25: float = 8.0, co2: float = 420.0)`, a mutable dataclass.
- `Room(name: str, volume_m3: float, sensors: tuple[Sensor, ...], temperature: float, humidity: float, co2: float = 450.0)` with state `window: str` (`"closed" | "ajar" | "open"`), `people: int`, `cooking: bool`, `hood: bool`, `heating_target: float | None`, `smoke: float`, `pm25: float`, `pressure: float`.
- `Room.step(outdoor: Outdoor) -> None` advances one minute. `Room.readings(instant: datetime, rng: random.Random) -> list[dict]` returns one contract record per sensor, with small Gaussian sensor noise.
- Subclasses with default sensors (ids `office-01`, `bedroom-01`, `kitchen-01`, `balcony-01`): `Office`, `Bedroom`, `Kitchen` (+smoke), `Balcony` (+pressure, pm25; mirrors `Outdoor` each step).

**Model (first-order mixing, per minute):**
- Air exchange `k = ACH / 60`, with ACH closed 0.3, ajar 2.0, open 6.0, plus 8.0 when `hood`.
- `co2 += people * 300 / volume_m3 + k * (outdoor.co2 - co2)` (≈0.3 L/min CO2 per person).
- `temperature += k * (outdoor.temperature - temperature) + 0.02 * (heating_target - temperature) [if set] + 0.004 * people + 0.12 * cooking`.
- `humidity` relaxes to outdoor at `k`, `+0.15` per minute while cooking, clamped to 0–100.
- `smoke += 0.35 * cooking - k * smoke`, floored at 0.
- Balcony copies outdoor temperature, humidity, pressure, pm25 and co2 each step.

- [ ] Tests: `test_closed_office_co2_rises` (1 person, 120 steps → co2 > 1200); `test_opening_window_drops_co2` (from 1600, `window="open"`, 30 steps → < 800); `test_cooking_raises_smoke_and_heat`; `test_values_stay_physical` (random event mix for 600 steps: co2 ≥ outdoor.co2 − 1, 0 ≤ humidity ≤ 100, smoke ≥ 0); `test_readings_pass_contract`.
- [ ] Run → FAIL; implement; run → PASS; ruff + ty; commit.

### Task 3: Scenarios

**Files:** Create `scenarios.py`; Test: `checks/test_home.py`

**Interfaces (produces):**
- `Event(clock: str, room: str, action: str, label: str, value: object = True)`, a frozen dataclass. `action` is one of `window`, `people`, `cooking`, `hood`, `heating`, `outdoor`; for `outdoor`, `value` is a dict of `Outdoor` fields to set.
- `Scenario(key, title, story, start: datetime, minutes: int, make_rooms: Callable[[], list[Room]], outdoor: Callable[[], Outdoor], events: tuple[Event, ...], seed: int)`.
- `Scenario.run() -> Iterator[list[dict]]` yields one minute of readings at a time, applying the events due at that minute before stepping.
- `Scenario.events_payload() -> list[dict]`: `{"time": iso-utc, "room", "label"}`.
- `SCENARIOS: dict[str, Scenario]` with keys `office_day`, `bedroom_closed`, `bedroom_ajar`, `kitchen_no_vent`, `kitchen_vent`, `weather_front`.
- `COMPARISONS: dict[str, tuple[str, str]]` = `{"bedroom": ("bedroom_closed", "bedroom_ajar"), "kitchen": ("kitchen_no_vent", "kitchen_vent")}`.

**Scenario content (dates on 2026-10-05, Europe/Kyiv local clock rendered in UTC+03:00 strings):**
- `office_day`: 08:30–18:30. 09:00 arrive (1 person, window closed, heating 22). 15:00 open the window. 15:40 close it.
- `bedroom_closed` / `bedroom_ajar`: 22:00–07:30. 22:30 two people in bed. Window closed vs ajar from 22:30. Outdoor 6 °C.
- `kitchen_no_vent` / `kitchen_vent`: 17:00–21:00. 18:00 cooking starts, 19:00 it stops. The vent variant opens the window and turns on the hood at 18:00, and closes both at 19:30.
- `weather_front`: 06:00 to 06:00 the next day, all four rooms. Balcony pressure falls 1018 → 1002 between 08:00 and 16:00 (via hourly `outdoor` events). At 18:00 outdoor drops to 2 °C and PM2.5 rises to 35. At 19:00 the office and bedroom windows open (label "Airing in the cold"), closing at 20:00.

- [ ] Tests: `test_same_seed_same_output`; `test_comparison_pairs_share_span` (same `minutes` and clock start time); `test_office_day_story` (CO2 max before 15:00 > 1400 and CO2 at 15:30 < 900); `test_bedroom_closed_worse_than_ajar` (mean CO2 between 02:00 and 07:00: closed > 1400, ajar < 1000); `test_kitchen_vent_clears_smoke` (smoke at 19:45 is lower with vent than without); `test_weather_front_pressure_falls`.
- [ ] Tune the coefficients in Task 2 only if a story test fails. Commit.

### Task 4: Simulator CLI

**Files:** Rewrite `simulate.py`; Create `data/scenarios/*.csv`, `data/scenarios/*.events.json`; Test: `checks/test_home.py`

**Interfaces (produces):**
- `write_scenario(scenario: Scenario, csv_path: Path) -> int` writes the full CSV and `<stem>.events.json` beside it, and returns the row count.
- `replay(scenario: Scenario, csv_path: Path, speed: float, reset: bool) -> None` writes the header (truncating when `reset` or the file is missing), then appends one minute per `60 / speed` seconds, rewriting the events file with the events already reached.
- CLI: `uv run simulate.py --write-all` writes to `data/scenarios/`. `uv run simulate.py --scenario office_day --speed 60 [--reset]` writes to `output/live/office_day.csv`. `--list` prints keys and titles.
- `load_events(csv_path: Path) -> list[dict]` (in `scenarios.py`) returns `[]` when the events file is missing.

- [ ] Tests (temp dirs): `test_write_scenario_reads_back` (`read_csv` returns `minutes × sensors` records); `test_replay_reset_truncates` (two runs with `speed=1e9`, `reset=True` → same row count as one run); `test_missing_events_file_is_empty`.
- [ ] Implement; run `uv run simulate.py --write-all`; commit the generated data.

### Task 5: Dashboard pages

**Files:** Modify `dashboard.py` (becomes the `st.navigation` entry). Create `app/charts.py`, `app/data.py`, `app/page_scenarios.py`, `app/page_live.py`, `app/page_calibration.py` (the current page body moves here). Test: `checks/test_home.py` for `app/data.py`.

**Interfaces (produces):**
- `app/data.py`: `read_latest(path: Path) -> tuple[list[dict], str | None]` (moved from `dashboard.py`, same behaviour) and `to_frame(records) -> pd.DataFrame`.
- `app/charts.py`: `ZONES: dict[str, list[tuple[float, float, str]]]` (co2: 400–800 good, 800–1400 stuffy, 1400–5000 bad; pm25: 15+ above WHO; smoke: 4+ alarm). `metric_chart(series: dict[str, pd.DataFrame], metric: str, events: list[dict]) -> go.Figure` draws one line per labelled series, a shaded zone band, and dashed vertical lines with event labels.
- Scenarios page: pick a story (the comparisons show as "Bedroom: window closed vs ajar" and "Kitchen: no ventilation vs ventilation"), story text, one chart per metric for the chosen room, and KPI tiles (peak CO2, minutes above 1400 ppm, peak smoke).
- Live page: pick a file in `output/live/`, refreshing every N seconds through `st.fragment(run_every=...)`, with the same charts and the markers reached so far. When no live file exists, show the exact command to start one.
- Calibration page: unchanged behaviour. It defaults to `data/readings.csv`.

- [ ] Test `test_read_latest_keeps_last_good` (write a valid CSV, read it, append half a line, read again → same records with an error message).
- [ ] Implement; run the app; check all three pages in the browser (no console errors; the live count grows while `simulate.py` runs).
- [ ] Commit.

### Task 6: Docs, screenshots, PR

**Files:** `README.md` (dashboard section: scenarios, commands), `docs/screenshots/*.png`, the PR #2 description.

- [ ] Take headless Edge screenshots: office day, bedroom comparison, kitchen comparison, weather front, live page.
- [ ] Full suite, ruff, ty. Commit, push to `fork`, and update the PR #2 body (`gh pr edit 2 --repo Gugau21/python-in-ent-lab --body-file ...`).
