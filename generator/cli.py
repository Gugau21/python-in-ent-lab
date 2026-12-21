"""Command line: ``python generate.py --help``."""
import argparse
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .files import write_dataset
from .stream import paced, simulate, until

DEFAULT_FOLDER = Path(__file__).resolve().parent.parent / "generated"
STORY_END = "20:00"  # the story day's "now" on slides 5, 6 and 8


def parse_offset(text: str) -> timezone:
    sign = -1 if text.startswith("-") else 1
    hours, _, minutes = text.lstrip("+-").partition(":")
    return timezone(sign * timedelta(hours=int(hours), minutes=int(minutes or 0)))


def parse_time(text: str, tz: timezone) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment.replace(tzinfo=tz) if moment.tzinfo is None else moment


def story_day_for(start: datetime, end: datetime, choice: str) -> date | None:
    """Which day replays the presentation's story ("auto": the latest one that fits)."""
    if choice == "none":
        return None
    if choice == "demo":
        return end.date()
    if choice != "auto":
        return date.fromisoformat(choice)
    day = end.date() if end.strftime("%H:%M") >= STORY_END else end.date() - timedelta(days=1)
    return day if day >= start.date() else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="generate.py",
        description="Generate simulated smart-home sensor data (4 rooms, 14 streams, one reading per minute).",
        epilog="Examples:\n"
               "  python generate.py                         # last 30 days up to now\n"
               "  python generate.py --days 90 --every 5     # 3 months, a reading every 5 min\n"
               "  python generate.py --end 2026-12-20T20:00  # ends at the slides' 'now'\n"
               "  python generate.py --live                  # 30 days, then keep adding readings in real time\n"
               "  python generate.py --live --speed 60       # live, one simulated minute per second\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--days", type=float, default=30.0, help="days of history (default 30)")
    parser.add_argument("--end", help="last moment of history, e.g. 2026-12-20T20:00 (default: now)")
    parser.add_argument("--utc-offset", default="+01:00", help="timezone of the flat (default +01:00)")
    parser.add_argument("--every", type=int, default=1, choices=(1, 2, 5, 10, 15, 30, 60),
                        help="minutes between readings in the files (default 1)")
    parser.add_argument("--seed", type=int, default=42, help="same seed + same arguments = same data")
    parser.add_argument("--story", default="auto",
                        help="day that replays the presentation's scenarios: auto (latest day "
                             "whose 20:00 is in range), demo (2-min live morning sequence after 08:10), "
                             "none, or a date like 2026-12-17")
    parser.add_argument("--out", type=Path, default=DEFAULT_FOLDER, help="output folder (default generated/)")
    parser.add_argument("--jsonl", action="store_true", help="also write readings.jsonl")
    parser.add_argument("--live", action="store_true",
                        help="after the history, keep generating new readings forever (Ctrl+C stops)")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="live mode: simulated time per real time (1 = real time, 60 = 1 min per s)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.days <= 0:
        parser.error("--days must be positive")
    if args.speed <= 0:
        parser.error("--speed must be positive")
    tz = parse_offset(args.utc_offset)
    end = parse_time(args.end, tz) if args.end else datetime.now(tz)
    end = end.replace(second=0, microsecond=0)
    start = end - timedelta(days=args.days)
    story = story_day_for(start, end, args.story)
    story_kind = "demo" if args.story == "demo" else "slides"

    ticks = simulate(start, seed=args.seed, story_days=[story] if story else [],
                     story_kind=story_kind)
    ticks = paced(ticks, live_from=end, speed=args.speed) if args.live else until(ticks, end)

    metadata = {
        "generator": "generator (python generate.py)",
        "seed": args.seed,
        "start": start.isoformat(),
        "end": None if args.live else end.isoformat(),
        "live_from": end.isoformat() if args.live else None,
        "every_minutes": args.every,
        "story_day": story.isoformat() if story and story_kind == "slides" else None,
        "story_kind": story_kind if story else None,
        "arguments": sys.argv[1:] if argv is None else argv,
    }
    story_label = f"{story} ({story_kind})" if story and story_kind == "demo" else (story or "none")
    print(f"Generating {args.days:g} days, {start:%Y-%m-%d %H:%M} -> {end:%Y-%m-%d %H:%M}"
          f" (story day: {story_label}) into {args.out}", flush=True)
    clock = time.monotonic()
    went_live = False

    def on_tick(writer, tick):
        nonlocal went_live
        if not args.live or tick.time < end:
            return
        writer.flush()
        if not went_live:
            went_live = True
            print(f"History done ({writer.count - 1} readings per stream) in {time.monotonic() - clock:.1f} s. "
                  f"Live now: a new reading every {60 * args.every / args.speed:g} s. Ctrl+C stops.",
                  flush=True)

    try:
        rows = write_dataset(ticks, args.out, every=args.every, jsonl=args.jsonl,
                             metadata=metadata, on_tick=on_tick)
    except KeyboardInterrupt:
        print("Stopped.")
        return 0
    print(f"Done in {time.monotonic() - clock:.1f} s: {rows} timestamps x 14 streams "
          f"= {rows * 14} readings in {args.out}")
    return 0
