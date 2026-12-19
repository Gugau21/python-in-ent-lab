"""Generate simulated smart-home sensor data. See docs/DATA_GENERATOR.md.

    uv run generate.py            # last 30 days, one reading per minute -> generated/
    uv run generate.py --live     # ... then keep adding readings in real time
    uv run generate.py --help     # all options
"""
from sensordata.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
