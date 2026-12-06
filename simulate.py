"""Generate scenario data: whole files for the Scenarios page, or a live replay.

    uv run simulate.py --list                         # what can be played
    uv run simulate.py --write-all                    # regenerate scenario_data/
    uv run simulate.py --scenario office_day          # live, 60x speed (1 minute/s)
    uv run simulate.py --scenario bedroom_closed --speed 300 --reset

A live replay appends one simulated minute at a time to output/live/<key>.csv and
keeps <key>.events.json beside it, listing only the events already reached.
Without --reset an interrupted replay continues where the file ends; after editing
a scenario, use --reset so that old and new physics are not mixed in one file.
The finite fixtures in data/*.csv are never modified.
"""
import argparse
import csv
from datetime import datetime
import io
import json
from pathlib import Path
import time

from records import FIELDS
from scenarios import SCENARIOS, Scenario

HERE = Path(__file__).resolve().parent
SCENARIO_DIR = HERE / "scenario_data"
LIVE_DIR = HERE / "output" / "live"


def _lines(readings: list[dict]) -> str:
    buffer = io.StringIO()
    csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n").writerows(readings)
    return buffer.getvalue()


def _write_events(csv_path: Path, events: list[dict]) -> None:
    csv_path.with_suffix(".events.json").write_text(
        json.dumps(events, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def write_scenario(scenario: Scenario, csv_path: Path) -> int:
    """Write a whole scenario and its events file; return the number of readings."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        stream.write(",".join(FIELDS) + "\n")
        for minute in scenario.run():
            stream.write(_lines(minute))
            count += len(minute)
    _write_events(csv_path, scenario.events_payload())
    return count


def _prepare(csv_path: Path, sensors: int, reset: bool) -> int:
    """Leave the file as a header plus whole minutes; return how many minutes it holds.

    A replay stopped mid-write can leave half a line or part of a minute; both are
    cut off here, so resuming never glues rows together or repeats a minute.
    """
    header = ",".join(FIELDS) + "\n"
    if reset or not csv_path.exists():
        csv_path.write_text(header, encoding="utf-8", newline="\n")
        return 0
    text = csv_path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    rows = [line for line in lines[1:] if line.endswith("\n")] if lines[:1] == [header] else []
    done = len(rows) // sensors
    kept = header + "".join(rows[:done * sensors])
    if kept != text:
        csv_path.write_text(kept, encoding="utf-8", newline="\n")
    return done


def replay(scenario: Scenario, csv_path: Path, speed: float, reset: bool) -> None:
    """Append the scenario minute by minute; speed 60 means one minute per second."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    sensors = sum(len(room.sensors) for room in scenario.make_rooms())
    done = _prepare(csv_path, sensors, reset)
    events = scenario.events_payload()
    delay = 60.0 / speed

    for index, minute in enumerate(scenario.run()):
        if index < done:
            continue  # already in the file from an earlier, interrupted run
        if delay > 0.001:
            time.sleep(delay)
        # One write per minute, so a reader rarely catches half a line.
        with csv_path.open("a", encoding="utf-8", newline="") as stream:
            stream.write(_lines(minute))
        now = minute[0]["time"]
        _write_events(csv_path, [e for e in events if e["time"] <= now])
        if delay > 0.001:
            clock = datetime.fromisoformat(now).astimezone(scenario.start.tzinfo)
            print(f"{scenario.key} {clock:%H:%M}: {len(minute)} readings")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="show the scenarios")
    parser.add_argument("--write-all", action="store_true", help="regenerate scenario_data/")
    parser.add_argument("--scenario", choices=sorted(SCENARIOS))
    parser.add_argument("--speed", type=float, default=60.0,
                        help="simulated minutes per real minute (default 60)")
    parser.add_argument("--reset", action="store_true", help="start the live file again")
    args = parser.parse_args()

    if args.list:
        for key, scenario in SCENARIOS.items():
            print(f"{key:16} {scenario.title}")
    elif args.write_all:
        for key, scenario in SCENARIOS.items():
            path = SCENARIO_DIR / f"{key}.csv"
            print(f"{path.relative_to(HERE).as_posix()}: {write_scenario(scenario, path)} readings")
    elif args.scenario:
        path = LIVE_DIR / f"{args.scenario}.csv"
        print(f"Replaying {args.scenario} into {path.relative_to(HERE).as_posix()} "
              f"at {args.speed:g}x. Ctrl+C to stop.")
        try:
            replay(SCENARIOS[args.scenario], path, args.speed, args.reset)
            print("Scenario finished.")
        except KeyboardInterrupt:
            print("Stopped; run again without --reset to continue.")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
