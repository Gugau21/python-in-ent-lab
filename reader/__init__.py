"""Stage 2: turn the generator's files into checked records (see docs/DATA_CONTRACT.md).

    from reader import read_readings, read_events_csv, read_metadata_json

    records = read_readings("generated/readings.csv")   # list of dicts, one per reading
    events = read_events_csv("generated/events.csv")

Only the standard library is used, so the readers and their tests run without
pandas or Streamlit.
"""
from .readers import (
    iter_json_lines, iter_long_csv, iter_readings, iter_wide_csv,
    read_events_csv, read_json_lines, read_long_csv, read_metadata_json, read_readings, read_wide_csv,
)
from .validation import (
    EVENT_COLUMNS, READING_COLUMNS, UNIT_OF_METRIC, BadDataError, check_timestamp, parse_event, parse_record,
)

__all__ = [
    "EVENT_COLUMNS", "READING_COLUMNS", "UNIT_OF_METRIC", "BadDataError",
    "check_timestamp", "parse_event", "parse_record",
    "iter_json_lines", "iter_long_csv", "iter_readings", "iter_wide_csv",
    "read_events_csv", "read_json_lines", "read_long_csv", "read_metadata_json",
    "read_readings", "read_wide_csv",
]
