"""Generate simulated smart-home sensor data. See docs/ARCHITECTURE.md, part 1.

    python generate.py            # last 30 days, one reading per minute -> generated/
    python generate.py --live     # ... then keep adding readings in real time
    python generate.py --help     # all options
"""
from generator.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
