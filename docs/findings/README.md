# Findings

One markdown file per discovered fact about the internal structure of a map/firmware update pack,
numbered in discovery order (`0001-slug.md`, `0002-slug.md`, ...). Each entry should state:

- **Date** and **source pack** (version, `ecuType`/head-unit family) — never the raw bytes.
- **Method**: how the fact was established (e.g. "ran `openpu-maps inspect --json` on the
  extracted tree", "hex-dumped offsets X–Y of file Z").
- **Observation**: the fact itself.
- A link back to the relevant question(s) in [`../../ANALYSIS.md`](../../ANALYSIS.md).

## Rule: no raw proprietary bytes, ever

Findings are written up as prose and/or structured data (JSON snippets describing *shape*, not
*content*). Real downloaded packs and anything extracted from them stay in the gitignored local
cache (`.cache/`) — never committed, not even as small excerpts. This keeps the repository free of
TomTom's proprietary map data and avoids any copyright exposure.
