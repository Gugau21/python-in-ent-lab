"""The record contract: one checked dictionary per reading (see docs/ARCHITECTURE.md, part 2).

Every reader calls `parse_record` (or `parse_event`) for each row it reads, so the
rules live in one place and all file formats give the same records.
"""
import math
from collections.abc import Mapping
from datetime import datetime

#: The unit each metric must be written in. A reading in another unit is rejected,
#: never converted.
UNIT_OF_METRIC: dict[str, str] = {
    "temperature": "C",
    "humidity": "%",
    "co2": "ppm",
    "smoke": "%obs/m",
    "pressure": "hPa",
    "pm25": "ug/m3",
}

READING_COLUMNS: tuple[str, ...] = ("time", "room", "sensor_id", "metric", "value", "unit")
EVENT_COLUMNS: tuple[str, ...] = ("time", "room", "kind", "label")


class BadDataError(ValueError):
    """A row breaks the record contract. Readers add the file and line to the message."""


def check_timestamp(text: object) -> str:
    """Check an ISO 8601 timestamp with a timezone; return it in one standard spelling.

    The offset is kept as written (the generator writes the flat's local time,
    e.g. +01:00), so compare times as datetimes, not as text.
    """
    if not isinstance(text, str):
        raise BadDataError(f"time {text!r} is not text")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise BadDataError(f"time {text!r} is not ISO 8601") from None
    if moment.utcoffset() is None:
        raise BadDataError(f"time {text!r} has no timezone")
    return moment.isoformat()


def _nonempty_text(raw: Mapping, field: str) -> str:
    value = raw[field]
    if not isinstance(value, str) or not value.strip():
        raise BadDataError(f"{field} {value!r} is not non-empty text")
    return value


def _to_finite_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise BadDataError(f"value {value!r} is not a number")
    try:
        number = float(value)
    except ValueError:
        raise BadDataError(f"value {value!r} is not a number") from None
    if not math.isfinite(number):
        raise BadDataError(f"value {value!r} is not finite")
    return number


def _check_fields_present(raw: Mapping, fields: tuple[str, ...]) -> None:
    if not isinstance(raw, Mapping):
        raise BadDataError(f"expected an object with fields {', '.join(fields)}, got {type(raw).__name__}")
    missing = [f for f in fields if raw.get(f) is None]
    if missing:
        raise BadDataError(f"missing {', '.join(missing)}")


def parse_record(raw: Mapping) -> dict:
    """Check one reading and return a new record with exactly the six contract fields.

    Raises BadDataError at the first broken rule. Extra fields are ignored.
    Nothing is sorted, calibrated, deduplicated or dropped here.
    """
    _check_fields_present(raw, READING_COLUMNS)
    metric = _nonempty_text(raw, "metric")
    if metric not in UNIT_OF_METRIC:
        raise BadDataError(f"metric {metric!r} is not one of {', '.join(UNIT_OF_METRIC)}")
    unit = _nonempty_text(raw, "unit")
    if unit != UNIT_OF_METRIC[metric]:
        raise BadDataError(f"unit {unit!r} is wrong for {metric}, expected {UNIT_OF_METRIC[metric]!r}")
    return {
        "time": check_timestamp(raw["time"]),
        "room": _nonempty_text(raw, "room"),
        "sensor_id": _nonempty_text(raw, "sensor_id"),
        "metric": metric,
        "value": _to_finite_float(raw["value"]),
        "unit": unit,
    }


def parse_event(raw: Mapping) -> dict:
    """Check one labelled moment from events.csv and return a new event record."""
    _check_fields_present(raw, EVENT_COLUMNS)
    label = raw["label"]
    if not isinstance(label, str):
        raise BadDataError(f"label {label!r} is not text")
    return {
        "time": check_timestamp(raw["time"]),
        "room": _nonempty_text(raw, "room"),
        "kind": _nonempty_text(raw, "kind"),
        "label": label,
    }
