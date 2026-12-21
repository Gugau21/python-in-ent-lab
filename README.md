# Smart home room sensors

AGH Python lab project by Oleksandr Lypiatskyi, Andrei Didenko, Yehor Karabanov
and Nazar Bezmenov.

A flat has four rooms (office, bedroom, kitchen, balcony) with 14 sensors that
measure temperature, humidity, CO₂, smoke density, pressure and PM2.5. We
simulate their readings and turn them into graphics that tell you when to act:
open a window, switch on the cooker hood, stay inside. The plan and the four
graphics are in [docs/py-in-the-ent.pptx](docs/py-in-the-ent.pptx).

## How the data flows

```
generate.py  →  generated/*.csv  →  reader/  →  viz/  →  ui/ + app.py (Streamlit)
```

1. The generator (`generator/`, started by `generate.py`) simulates the flat
   minute by minute and writes CSV files to `generated/`.
2. The readers (`reader/`) turn those files into checked records, all at once
   or, in live mode, only the rows added since the last read.
3. `viz/` shapes the records for the screen: latest values with their badges,
   time series with zones and VPD comfort data. It returns DataFrames and
   dataclasses only.
4. `app.py` and `ui/` render the four dashboard views in Streamlit (live tiles,
   room floor plan, metric over time, and VPD comfort) with a light/dark mode
   toggle.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains each stage in its own
part, including how Python generators drive the simulation, and lists the
functions each stage gives the next one.

## Install

The project uses [uv](https://docs.astral.sh/uv/). Install it once
(`curl -LsSf https://astral.sh/uv/install.sh | sh`, or see its docs for
Windows), then run in the project folder:

```bash
uv sync
```

This creates `.venv/` with Python 3.12 and the exact package versions from
`uv.lock`. The first run downloads about 35 packages, mostly for Streamlit.
`uv run` uses that environment, so you never need to activate it.

To add a package, run `uv add <name>` and commit the changed `pyproject.toml`
and `uv.lock`.

## Run it

```bash
uv run generate.py                                                        # last 30 days → generated/
uv run generate.py --end 2026-12-20T20:00                                 # ends at the time shown on the slides
uv run generate.py --end 2026-12-20T08:10 --live --speed 30 --story demo  # 2-minute live morning demo
uv run generate.py --live --speed 60                                      # keeps adding readings, 1 simulated minute per second
uv run streamlit run app.py                                               # start the Streamlit dashboard
uv run python -m unittest discover -s tests -p "*.py" -v
```

Generator options, file formats and the story day are in part 1 of
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Layout

```
generator/    simulation package         generate.py   generator entry point
reader/       file readers               app.py        Streamlit entry point
viz/          data for the graphics      ui/           Streamlit pages, charts & theme
tests/        unit tests                 .streamlit/   Streamlit client configuration
docs/         slides, architecture       generated/    generator output (not in git)
```
