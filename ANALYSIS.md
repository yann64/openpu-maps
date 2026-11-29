# Feasibility assessment: custom map packs for unsupported head units

This is the living summary of what openpu-maps has learned, and still needs to learn, to answer
the project's central question: **can a map pack be built for a vehicle/head-unit no longer
returned by `getAvailableUpdate`, starting from map packs for a still-supported one?**

Each question is seeded now as "unknown" and will be updated as real packs are inspected, with
links to the detailed write-up in [`docs/findings/`](docs/findings/).

## Open questions

1. **Format scope** — Is the map archive's internal format tied to a specific `ecuType`/WAVE
   (e.g. `NAC_EUR_WAVE2` vs `WAVE4`), or is it generic across NAC waves (and across RCC/AIO/Crony)?
   Status: unknown.

2. **`UpdateInfo.xml` role** — Does it contain a manifest/version/checksum that the head unit
   validates against the rest of the archive's contents, or is it purely informational (openpu's
   own handling — always discarding it before writing to the USB stick — suggests the latter, but
   this hasn't been confirmed from the map side)? Status: unknown.

3. **Integrity/authenticity** — Is there any cryptographic signature covering the map payload? The
   map update's `licenseURL` being empty (unlike firmware, which always has one) is itself a data
   point suggesting maps may be validated differently, or not at all, by the head unit. Status:
   unknown.

4. **Repackaging feasibility** — Starting from a real, valid map pack for a *supported*
   `ecuType`/wave, could its contents be adapted (region selection, metadata) to work for a vehicle
   whose `ecuType` is no longer returned by the backend at all? Status: unknown — this is the
   project's end goal and depends on answers to 1–3.

## Findings

See [`docs/findings/`](docs/findings/) for the detailed, dated write-ups as they accumulate. None
yet.
