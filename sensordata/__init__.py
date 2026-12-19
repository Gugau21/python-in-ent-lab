"""Simulated smart-home sensors: 4 rooms, 14 data streams, one reading per minute.

Generate files:   python generate.py            (see docs/DATA_GENERATOR.md)
Stream in code:   from sensordata.stream import simulate, until, records

Only the standard library is used.
"""
from .catalog import COLUMNS, INDOOR_ROOMS, METRICS, ROOMS, STREAMS
from .stream import Event, Tick, events, paced, records, simulate, until

__all__ = [
    "COLUMNS", "INDOOR_ROOMS", "METRICS", "ROOMS", "STREAMS",
    "Event", "Tick", "events", "paced", "records", "simulate", "until",
]
