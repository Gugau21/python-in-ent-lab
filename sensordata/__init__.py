"""Simulated smart-home sensors: 4 rooms, 14 data streams, one reading per minute.

Generate files:   uv run generate.py            (see docs/DATA_GENERATOR.md)
Read them:        from sensordata import load;  load.wide(), load.latest(), load.events()
Stream in code:   from sensordata.stream import simulate, until, records

`sensordata.load` needs pandas; the generator itself uses only the standard library.
"""
from .catalog import COLUMNS, INDOOR_ROOMS, METRICS, ROOMS, STREAMS, ZONES, pressure_tendency, zone_for
from .stream import Event, Tick, events, paced, records, simulate, until

__all__ = [
    "COLUMNS", "INDOOR_ROOMS", "METRICS", "ROOMS", "STREAMS", "ZONES",
    "Event", "Tick", "events", "paced", "pressure_tendency", "records", "simulate", "until",
    "zone_for",
]
