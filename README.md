# OpenPU Maps

A research toolkit to download and reverse-engineer the satellite-navigation map update packs
that Peugeot/Stellantis distributes (via TomTom) through the "Majestic" backend used by the
official "Peugeot Update" application. The goal is to understand the internal structure of these
map packs well enough to assess whether a **custom map pack could feasibly be built for a vehicle
whose head unit is no longer officially supported** (i.e. no longer returned by the backend's
`getAvailableUpdate` call).

> Independent project, not affiliated with Stellantis, Peugeot or TomTom. The names mentioned are
> trademarks of their respective owners.
>
> This is a **research / reverse-engineering toolkit**, not a tool for distributing modified or
> pirated map data. It does not produce, host or distribute any modified map pack or TomTom
> proprietary content — only documentation of what is learned (see [`ANALYSIS.md`](ANALYSIS.md)
> and [`docs/findings/`](docs/findings/)).

- Sibling project: [openpu](https://github.com/yann64/openpu) reimplements the official "Peugeot
  Update" application in C++ (firmware/map download, USB stick preparation). openpu-maps reuses
  its already-documented protocol (see [`docs/majestic-api.md`](docs/majestic-api.md)) but is an
  independent Python codebase focused on analysis rather than on preparing an installable USB
  stick.
- License: [MIT](LICENSE)
- Release history: [CHANGELOG.md](CHANGELOG.md)

## What it does

- Talks to the Majestic API to look up a vehicle's head unit and available firmware/map updates
  (`check`, `fetch-updates`).
- Downloads a firmware or map update with the same resumable-HTTP protocol as the real
  application (`download`).
- Inspects the internal structure of a downloaded update (tar archive or extracted directory):
  entry list, size histogram by extension, and the content of any `UpdateInfo.xml` manifest
  (`inspect`) — the first real reverse-engineering entry point.
- Exposes raw API responses for debugging/diffing against the documented protocol
  (`raw-devices`, `raw-updates`).

## Installing / developing

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
ruff check . && ruff format --check .
```

Requires Python ≥ 3.12 (for `tarfile`'s built-in extraction-filter security defaults).

## Usage

```sh
openpu-maps check VF3XXXXXXXXXXXXXX
openpu-maps fetch-updates VF3XXXXXXXXXXXXXX --json
openpu-maps download VF3XXXXXXXXXXXXXX --map --dir .cache/packs
openpu-maps inspect .cache/packs/PSA_map-eur_31.0.0-r0-NAC_EUR_WAVE2.tar --json
```

## Project layout

```
src/openpu_maps/
├── vin.py        VIN validation
├── models.py     Majestic API data model and JSON parsing
├── http.py       Transport abstraction + requests-based implementation
├── api.py        Majestic API client (devices / getAvailableUpdate)
├── download.py   Resumable download (maps/firmware) and small download (license)
├── archive.py    Tar inspection/extraction (stdlib tarfile)
├── formats/      Per-file-format parsers, grown incrementally as formats are identified
├── analysis/     Structural inspection — the first reverse-engineering entry point
└── cli.py        Command-line interface
```

See [`docs/majestic-api.md`](docs/majestic-api.md) for the protocol reference and
[`ANALYSIS.md`](ANALYSIS.md) for the running feasibility assessment.
