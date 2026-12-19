"""Read the generator's files into records (see docs/DATA_CONTRACT.md).

    readings.csv        read_long_csv / iter_long_csv        one reading per row
    readings_wide.csv   read_wide_csv / iter_wide_csv        one minute per row, needs metadata.json
    readings.jsonl      read_json_lines / iter_json_lines    one reading per line
    events.csv          read_events_csv                      labelled moments
    metadata.json       read_metadata_json                   how the data was made, rooms, streams

The three readings formats give the same records in the same order. `iter_*`
are lazy generators (a month is ~600,000 readings); `read_*` return a list.
`read_readings` picks the reader from the file.

A last line without a line break is left out: in live mode the generator may
be halfway through writing it. Any other bad row stops the reader with a
BadDataError that names the file and line.
"""
import csv
import json
from collections.abc import Iterable, Iterator
from pathlib import Path

from .validation import EVENT_COLUMNS, READING_COLUMNS, BadDataError, parse_event, parse_record


def _finished_lines(stream: Iterable[str]) -> Iterator[str]:
    """Pass every line that ends in a line break; drop a half-written last line."""
    for line in stream:
        if line.endswith("\n"):
            yield line


def _checked_csv_rows(path: Path, fields: tuple[str, ...]) -> Iterator[tuple[int, dict]]:
    """Yield (line number, row) from a CSV file whose header has `fields` (in any order)."""
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.DictReader(_finished_lines(stream))
        missing = [f for f in fields if f not in (rows.fieldnames or ())]
        if missing:
            raise BadDataError(f"{path}: header has no {', '.join(missing)} column")
        for row in rows:
            yield rows.line_num, row


def _located(path: Path, line: int, error: BadDataError) -> BadDataError:
    return BadDataError(f"{path}, line {line}: {error}")


def iter_long_csv(path: str | Path) -> Iterator[dict]:
    """Records from a long CSV file (readings.csv), in file order."""
    path = Path(path)
    for line, row in _checked_csv_rows(path, READING_COLUMNS):
        try:
            yield parse_record(row)
        except BadDataError as error:
            raise _located(path, line, error) from None


def iter_wide_csv(path: str | Path, metadata: dict | None = None) -> Iterator[dict]:
    """Records from readings_wide.csv: each row becomes one record per stream column.

    Which room, sensor and metric a column holds comes from `metadata` (by default
    metadata.json next to the file). The order is the same as in readings.csv.
    """
    path = Path(path)
    if metadata is None:
        metadata = read_metadata_json(path.with_name("metadata.json"))
    try:
        streams = {s["column"]: (s["room"], s["metric"]) for s in metadata["streams"]}
        sensors = {key: room["sensor_id"] for key, room in metadata["rooms"].items()}
        units = {key: metric["unit"] for key, metric in metadata["metrics"].items()}
    except (KeyError, TypeError, AttributeError) as error:
        raise BadDataError(f"metadata for {path} lacks the streams, rooms or metrics: {error!r}") from None

    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(_finished_lines(stream))
        header = next(rows, None)
        if not header or header[0] != "time":
            raise BadDataError(f"{path}: the first column must be 'time'")
        unknown = [c for c in header[1:] if c not in streams]
        if unknown:
            raise BadDataError(f"{path}: columns not in metadata: {', '.join(unknown)}")
        columns = [(index, *streams[c]) for index, c in enumerate(header) if index]
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise BadDataError(f"{path}, line {rows.line_num}: {len(row)} cells, expected {len(header)}")
            try:
                for index, room, metric in columns:
                    yield parse_record({
                        "time": row[0],
                        "room": room,
                        "sensor_id": sensors.get(room),
                        "metric": metric,
                        "value": row[index],
                        "unit": units.get(metric),
                    })
            except BadDataError as error:
                raise _located(path, rows.line_num, error) from None


def iter_json_lines(path: str | Path) -> Iterator[dict]:
    """Records from a JSON Lines file (readings.jsonl), one object per line."""
    path = Path(path)
    with path.open(encoding="utf-8") as stream:
        for line, text in enumerate(_finished_lines(stream), start=1):
            if not text.strip():
                continue
            try:
                yield parse_record(json.loads(text))
            except json.JSONDecodeError as error:
                raise BadDataError(f"{path}, line {line}: not JSON ({error.msg})") from None
            except BadDataError as error:
                raise _located(path, line, error) from None


def iter_readings(path: str | Path) -> Iterator[dict]:
    """Records from any readings file: *.jsonl, a long CSV or a wide CSV (told apart by the header)."""
    path = Path(path)
    if path.suffix == ".jsonl":
        return iter_json_lines(path)
    if path.suffix != ".csv":
        raise BadDataError(f"{path}: expected a .csv or .jsonl file")
    with path.open(encoding="utf-8", newline="") as stream:
        header = next(csv.reader(stream), [])
    return iter_long_csv(path) if "metric" in header else iter_wide_csv(path)


def read_long_csv(path: str | Path) -> list[dict]:
    return list(iter_long_csv(path))


def read_wide_csv(path: str | Path, metadata: dict | None = None) -> list[dict]:
    return list(iter_wide_csv(path, metadata))


def read_json_lines(path: str | Path) -> list[dict]:
    return list(iter_json_lines(path))


def read_readings(path: str | Path) -> list[dict]:
    return list(iter_readings(path))


def read_events_csv(path: str | Path) -> list[dict]:
    """Event records from events.csv (time, room, kind, label), in file order."""
    path = Path(path)
    events = []
    for line, row in _checked_csv_rows(path, EVENT_COLUMNS):
        try:
            events.append(parse_event(row))
        except BadDataError as error:
            raise _located(path, line, error) from None
    return events


def read_metadata_json(path: str | Path) -> dict:
    """The generator's metadata.json: seed, time range, story day, rooms, metrics, streams."""
    path = Path(path)
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise BadDataError(f"{path}: not JSON ({error.msg})") from None
    if not isinstance(metadata, dict):
        raise BadDataError(f"{path}: expected a JSON object")
    return metadata
