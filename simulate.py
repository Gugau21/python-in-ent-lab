"""Write simulated live sensor readings to a JSON Lines file.

Run it next to the dashboard:

    uv run simulate.py                       # busy-workday story, 1 sim minute per second
    uv run simulate.py --scenario normal     # calm, ordinary live data
    uv run simulate.py --speed 300           # 5 sim minutes per second
    uv run simulate.py --speed 0 --hours 24  # write a finished day as fast as possible

Output folder (default live/):
    readings.jsonl  one record per line, same shape as DATA_CONTRACT.md
    events.jsonl    labelled moments of the story ("Office window open", ...)
    status.json     the simulated clock and what the resident is doing now

The files are recreated on every start. Readings are deterministic: the same
--scenario, --seed, --start and --backfill-hours always give the same numbers.
"""
import argparse
import json
import os
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from home.scenarios import SCENARIOS
from home.simulation import House


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="workday")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--start",
        default=None,
        help="simulated start, e.g. 2026-12-07T06:30 (default: today 06:30)",
    )
    parser.add_argument(
        "--speed", type=float, default=60.0,
        help="simulated seconds per real second; 0 = as fast as possible",
    )
    parser.add_argument(
        "--backfill-hours", type=float, default=36.0,
        help="history written instantly before the live part starts",
    )
    parser.add_argument("--hours", type=float, default=None, help="stop after this many simulated hours")
    parser.add_argument("--out", type=Path, default=Path("live"))
    args = parser.parse_args(argv)
    if args.speed <= 0 and args.hours is None:
        parser.error("--speed 0 needs --hours, otherwise it would never stop")
    return args


def write_json_atomic(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    # On Windows the swap fails while the dashboard has the file open for a
    # moment; try again shortly, and skip this update if it stays busy.
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.01)


def main(argv=None) -> int:
    args = parse_args(argv)
    scenario = SCENARIOS[args.scenario]
    start_text = args.start or f"{date.today().isoformat()}T06:30"
    start = datetime.fromisoformat(start_text)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    day0 = start.replace(hour=0, minute=0, second=0, microsecond=0)

    first = int((start - day0).total_seconds() // 60) - int(args.backfill_hours * 60)
    live_from = int((start - day0).total_seconds() // 60)
    last = None if args.hours is None else live_from + int(args.hours * 60)

    house = House(scenario, day0, args.seed, first_day=first // 1440)
    args.out.mkdir(parents=True, exist_ok=True)
    readings_path = args.out / "readings.jsonl"
    events_path = args.out / "events.jsonl"
    status_path = args.out / "status.json"
    run_id = uuid.uuid4().hex[:8]
    status = {
        "run_id": run_id,
        "scenario": scenario.key,
        "scenario_title": scenario.title,
        "scenario_description": scenario.description,
        "seed": args.seed,
        "speed": args.speed,
        "live_from": (day0 + timedelta(minutes=live_from)).isoformat(),
    }

    with open(readings_path, "w", encoding="utf-8", newline="\n") as readings, open(
        events_path, "w", encoding="utf-8", newline="\n"
    ) as events:

        def emit(index: int, lines: list[str]) -> None:
            lines.extend(json.dumps(r) for r in house.step(index))
            for event in house.events_between(index, index):
                events.write(json.dumps(event) + "\n")

        def publish(index: int, state: str) -> None:
            write_json_atomic(
                status_path,
                {
                    **status,
                    "state": state,
                    "sim_time": (day0 + timedelta(minutes=index)).isoformat(),
                    "updated": datetime.now(timezone.utc).isoformat(),
                    "now": house.describe_now(),
                },
            )

        # 1) History: written in one go so the charts are not empty at start.
        lines: list[str] = []
        for index in range(first, live_from):
            emit(index, lines)
        readings.write("\n".join(lines) + "\n" if lines else "")
        readings.flush()
        events.flush()
        publish(live_from - 1, "running")
        print(
            f"[{run_id}] {scenario.title}: wrote {len(lines)} history records, "
            f"live from {start_text}, speed x{args.speed:g} -> {readings_path}",
            flush=True,
        )

        # 2) Live part: one simulated minute every 60/speed real seconds.
        index = live_from
        wall_start = time.monotonic()
        try:
            while last is None or index < last:
                if args.speed > 0:
                    due = wall_start + (index - live_from) * 60.0 / args.speed
                    pause = due - time.monotonic()
                    if pause > 0:
                        time.sleep(pause)
                lines = []
                emit(index, lines)
                readings.write("\n".join(lines) + "\n")
                readings.flush()
                events.flush()
                if args.speed > 0 or index % 60 == 0:
                    publish(index, "running")
                index += 1
        except KeyboardInterrupt:
            print("stopped", file=sys.stderr)
        publish(index - 1, "stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
