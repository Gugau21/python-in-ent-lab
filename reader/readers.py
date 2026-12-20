"""Read the generator's files into records (see docs/ARCHITECTURE.md, part 2).

    readings.csv        read_long_csv / iter_long_csv        one reading per row
    readings_wide.csv   read_wide_csv / iter_wide_csv        one minute per row, needs metadata.json
    readings.jsonl      read_json_lines / iter_json_lines    one reading per line
    events.csv          read_events_csv                      labelled moments
    metadata.json       read_metadata_json                   how the data was made, rooms, streams

The three readings formats give the same records in the same order. `iter_*`
are lazy generators (a month is ~600,000 readings); `read_*` return a list.
`read_readings` picks the reader from the file.

For live mode, `read_new_readings` and `read_new_events_csv` return only the
rows added since the last call, plus the ReadPosition to pass next time.

A last line without a line break is left out: in live mode the generator may
be halfway through writing it. Any other bad row stops the reader with a
BadDataError that names the file and line.
"""
import csv
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .validation import EVENT_COLUMNS, READING_COLUMNS, BadDataError, parse_event, parse_record


def _finished_lines(stream: Iterable[str]) -> Iterator[str]:
    """Pass every line that ends in a line break; drop a half-written last line."""
    for line in stream:
        if line.endswith("\n"):
            yield line


def _numbered_rows(lines: Iterable[str], first_line: int = 1) -> Iterator[tuple[int, list[str]]]:
    """(line number, cells) for each CSV row in `lines`, which start at line `first_line`; blank lines are skipped."""
    rows = csv.reader(lines)
    for cells in rows:
        if cells:
            yield first_line + rows.line_num - 1, cells


def _located(path: Path, line: int, error: BadDataError) -> BadDataError:
    return BadDataError(f"{path}, line {line}: {error}")


# ---- one function per format: rows or lines in, checked records out ---------------

def _check_header(path: Path, header: list[str], columns: tuple[str, ...]) -> None:
    missing = [c for c in columns if c not in header]
    if missing:
        raise BadDataError(f"{path}: header has no {', '.join(missing)} column")


def _long_records(path: Path, header: list[str], rows: Iterable[tuple[int, list[str]]]) -> Iterator[dict]:
    _check_header(path, header, READING_COLUMNS)
    for line, cells in rows:
        try:
            yield parse_record(dict(zip(header, cells)))
        except BadDataError as error:
            raise _located(path, line, error) from None


def _event_records(path: Path, header: list[str], rows: Iterable[tuple[int, list[str]]]) -> Iterator[dict]:
    _check_header(path, header, EVENT_COLUMNS)
    for line, cells in rows:
        try:
            yield parse_event(dict(zip(header, cells)))
        except BadDataError as error:
            raise _located(path, line, error) from None


@dataclass(frozen=True)
class _WideLayout:
    """What metadata.json says about the columns of readings_wide.csv."""
    streams: dict[str, tuple[str, str]]  # column -> (room, metric)
    sensors: dict[str, str]              # room -> sensor_id
    units: dict[str, str]                # metric -> unit


def _wide_layout(path: Path, metadata: dict | None) -> _WideLayout:
    if metadata is None:
        metadata = read_metadata_json(path.with_name("metadata.json"))
    try:
        return _WideLayout(
            streams={s["column"]: (s["room"], s["metric"]) for s in metadata["streams"]},
            sensors={key: room["sensor_id"] for key, room in metadata["rooms"].items()},
            units={key: metric["unit"] for key, metric in metadata["metrics"].items()},
        )
    except (KeyError, TypeError, AttributeError) as error:
        raise BadDataError(f"metadata for {path} lacks the streams, rooms or metrics: {error!r}") from None


def _wide_records(path: Path, header: list[str], rows: Iterable[tuple[int, list[str]]],
                  layout: _WideLayout) -> Iterator[dict]:
    """Each row becomes one record per stream column, in column order."""
    if not header or header[0] != "time":
        raise BadDataError(f"{path}: the first column must be 'time'")
    unknown = [c for c in header[1:] if c not in layout.streams]
    if unknown:
        raise BadDataError(f"{path}: columns not in metadata: {', '.join(unknown)}")
    columns = [(index, *layout.streams[c]) for index, c in enumerate(header) if index]
    for line, row in rows:
        if len(row) != len(header):
            raise BadDataError(f"{path}, line {line}: {len(row)} cells, expected {len(header)}")
        try:
            for index, room, metric in columns:
                yield parse_record({
                    "time": row[0],
                    "room": room,
                    "sensor_id": layout.sensors.get(room),
                    "metric": metric,
                    "value": row[index],
                    "unit": layout.units.get(metric),
                })
        except BadDataError as error:
            raise _located(path, line, error) from None


def _json_records(path: Path, lines: Iterable[str], first_line: int = 1) -> Iterator[dict]:
    for line, text in enumerate(lines, start=first_line):
        if not text.strip():
            continue
        try:
            yield parse_record(json.loads(text))
        except json.JSONDecodeError as error:
            raise BadDataError(f"{path}, line {line}: not JSON ({error.msg})") from None
        except BadDataError as error:
            raise _located(path, line, error) from None


# ---- whole files ------------------------------------------------------------------

def iter_long_csv(path: str | Path) -> Iterator[dict]:
    """Records from a long CSV file (readings.csv), in file order."""
    path = Path(path)
    with path.open(encoding="utf-8", newline="") as stream:
        rows = _numbered_rows(_finished_lines(stream))
        _, header = next(rows, (1, []))
        yield from _long_records(path, header, rows)


def iter_wide_csv(path: str | Path, metadata: dict | None = None) -> Iterator[dict]:
    """Records from readings_wide.csv: each row becomes one record per stream column.

    Which room, sensor and metric a column holds comes from `metadata` (by default
    metadata.json next to the file). The order is the same as in readings.csv.
    """
    path = Path(path)
    layout = _wide_layout(path, metadata)
    with path.open(encoding="utf-8", newline="") as stream:
        rows = _numbered_rows(_finished_lines(stream))
        _, header = next(rows, (1, []))
        yield from _wide_records(path, header, rows, layout)


def iter_json_lines(path: str | Path) -> Iterator[dict]:
    """Records from a JSON Lines file (readings.jsonl), one object per line."""
    path = Path(path)
    with path.open(encoding="utf-8") as stream:
        yield from _json_records(path, _finished_lines(stream))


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
    with path.open(encoding="utf-8", newline="") as stream:
        rows = _numbered_rows(_finished_lines(stream))
        _, header = next(rows, (1, []))
        return list(_event_records(path, header, rows))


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


# ---- live mode: only what was added since the last read ----------------------------

@dataclass(frozen=True)
class ReadPosition:
    """Where the last read of a file stopped: the byte where the next line starts, and that line's number.

    Pass it back unchanged; None means the start of the file.
    """
    offset: int
    line: int


def _new_lines(path: Path, since: ReadPosition | None, has_header: bool):
    """The header and the finished lines added since `since`.

    Returns (header cells, lines, line number of the first line, position after
    the last finished line). The header is None when the file has no finished
    header yet; then there are no lines either.
    """
    with path.open("rb") as stream:
        header = []
        start = since or ReadPosition(0, 1)
        if has_header:
            first = stream.readline()
            if not first.endswith(b"\n"):
                return None, [], start.line, since
            header = next(csv.reader([first.decode("utf-8")]), [])
            if since is None:
                start = ReadPosition(len(first), 2)
        if start.offset > 0:
            stream.seek(start.offset - 1)
            if stream.read(1) != b"\n":
                raise BadDataError(f"{path}: no line starts at byte {start.offset}; the file was rewritten "
                                   f"(generator restarted?), read it again from the start")
        data = stream.read()
    finished = data[:data.rfind(b"\n") + 1]
    lines = [line + "\n" for line in finished.decode("utf-8").split("\n")[:-1]]
    after = ReadPosition(start.offset + len(finished), start.line + len(lines))
    return header, lines, start.line, after


def read_new_readings(path: str | Path, since: ReadPosition | None = None,
                      metadata: dict | None = None) -> tuple[list[dict], ReadPosition | None]:
    """Records written to a readings file after `since`, and the position to pass next time.

        position = None
        records, position = read_new_readings("generated/readings_wide.csv", position)  # the whole file
        ...
        new, position = read_new_readings("generated/readings_wide.csv", position)      # only new rows

    With `since=None` it reads the whole file and gives the same records as
    read_readings. Works for all three formats (picked like read_readings);
    `metadata` is only used for the wide CSV. A half-written last line is left
    for the next call. A bad row raises BadDataError and returns nothing, so the
    same call can be retried. If the file was rewritten since `since` (the
    generator was restarted), it raises BadDataError: start again from None.
    The position is None until the CSV header has been written.
    """
    path = Path(path)
    if path.suffix not in (".csv", ".jsonl"):
        raise BadDataError(f"{path}: expected a .csv or .jsonl file")
    if path.suffix == ".jsonl":
        _, lines, first_line, after = _new_lines(path, since, has_header=False)
        return list(_json_records(path, lines, first_line)), after
    header, lines, first_line, after = _new_lines(path, since, has_header=True)
    if header is None:
        return [], after
    rows = _numbered_rows(lines, first_line)
    if "metric" in header:
        return list(_long_records(path, header, rows)), after
    return list(_wide_records(path, header, rows, _wide_layout(path, metadata))), after


def read_new_events_csv(path: str | Path,
                        since: ReadPosition | None = None) -> tuple[list[dict], ReadPosition | None]:
    """Events written to events.csv after `since`, and the position to pass next time (see read_new_readings)."""
    path = Path(path)
    header, lines, first_line, after = _new_lines(path, since, has_header=True)
    if header is None:
        return [], after
    return list(_event_records(path, header, _numbered_rows(lines, first_line))), after
