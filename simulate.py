"""Append new synthetic readings to a CSV file, so the dashboard has live data.

This is a demo helper, not part of the finite assignment. It copies the supplied
fixture to a separate live file once, then appends one new minute of readings
(every station, every metric) on each tick. The supplied data/ files never change.

    uv run simulate.py                  # append every 2 seconds, forever
    uv run simulate.py --interval 1 --ticks 30
    uv run simulate.py --reset          # start again from the fixture
"""
import argparse
from datetime import datetime, timedelta
from pathlib import Path
import random
import shutil
import time

from readers import read_csv
from records import FIELDS

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "data" / "readings.csv"
LIVE_PATH = HERE / "output" / "live" / "readings.csv"

# How far one step of the random walk may move, and the physical limits it keeps.
STEP = {"temperature": 0.3, "humidity": 1.0, "pressure": 0.4}
LIMITS = {"temperature": (15.0, 30.0), "humidity": (20.0, 80.0),
          "pressure": (990.0, 1030.0)}
DECIMALS = {"temperature": 2, "humidity": 1, "pressure": 1}


def latest_by_series(readings: list[dict]) -> dict:
    """Return the most recent record for every (room, sensor_id, metric) series."""
    latest = {}
    for reading in readings:
        key = (reading["room"], reading["sensor_id"], reading["metric"])
        if key not in latest or reading["time"] >= latest[key]["time"]:
            latest[key] = reading
    return latest


def next_rows(latest: dict, rng: random.Random) -> list[dict]:
    """Build one new minute of readings, one per series, from the previous values."""
    instant = max(datetime.fromisoformat(r["time"]) for r in latest.values())
    instant += timedelta(minutes=1)
    rows = []
    for (room, sensor_id, metric), previous in sorted(latest.items()):
        low, high = LIMITS[metric]
        value = previous["value"] + rng.uniform(-STEP[metric], STEP[metric])
        value = round(min(high, max(low, value)), DECIMALS[metric])
        rows.append({"time": instant.isoformat(), "room": room, "sensor_id": sensor_id,
                     "metric": metric, "value": value, "unit": previous["unit"]})
    return rows


def append_rows(path: Path, rows: list[dict]) -> None:
    """Append complete lines in one write, so a reader rarely sees half a row."""
    lines = []
    for row in rows:
        lines.append(",".join(str(row[name]) for name in FIELDS))
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write("\n".join(lines) + "\n")
        stream.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--path", type=Path, default=LIVE_PATH)
    parser.add_argument("--interval", type=float, default=2.0, help="seconds per tick")
    parser.add_argument("--ticks", type=int, default=0, help="0 means run until Ctrl+C")
    parser.add_argument("--reset", action="store_true", help="copy the fixture again")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()

    path: Path = args.path
    if args.reset or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FIXTURE, path)
        print(f"Started {path} from {FIXTURE.name}")

    rng = random.Random(args.seed)
    tick = 0
    try:
        while args.ticks == 0 or tick < args.ticks:
            time.sleep(args.interval)
            # The file is the source of truth: if someone reset or edited it, continue
            # from what is there now instead of from values remembered in memory.
            rows = next_rows(latest_by_series(read_csv(path)), rng)
            append_rows(path, rows)
            tick += 1
            print(f"{rows[0]['time']}: appended {len(rows)} readings")
    except KeyboardInterrupt:
        print("Stopped.")
    # Re-reading through the normal reader proves every appended line is valid.
    print(f"{path} now holds {len(read_csv(path))} valid readings.")


if __name__ == "__main__":
    main()
