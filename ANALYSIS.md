# Feasibility assessment: custom map packs for unsupported head units

This is the living summary of what openpu-maps has learned, and still needs to learn, to answer
the project's central question: **can a map pack be built for a vehicle/head-unit no longer
returned by `getAvailableUpdate`, starting from map packs for a still-supported one?**

Each question is seeded now as "unknown" and will be updated as real packs are inspected, with
links to the detailed write-up in [`docs/findings/`](docs/findings/).

## Open questions

1. **Format scope** — Is the map archive's internal format tied to a specific `ecuType`/WAVE
   (e.g. `NAC_EUR_WAVE2` vs `WAVE4`), or is it generic across NAC waves (and across RCC/AIO/Crony)?
   Status: **partial** — the map payload itself is NDS (an open, cross-vendor standard), wrapped
   in a TomTom `.ttpkg` container; `UpdateInfo.xml` explicitly declares a compatible-`EcuType`
   list, and the install script's `DataList.ini` lists many PSA-internal "Proj" platform codes
   with a wildcard `Hw`, suggesting one release is shared across a family rather than hand-tailored
   per exact ECU. Not yet compared against a second wave's pack. See
   [finding 0001](docs/findings/0001-top-level-structure.md).

2. **`UpdateInfo.xml` role** — Does it contain a manifest/version/checksum that the head unit
   validates against the rest of the archive's contents, or is it purely informational (openpu's
   own handling — always discarding it before writing to the USB stick — suggests the latter, but
   this hasn't been confirmed from the map side)? Status: **answered** — purely informational
   (type/version/size/provider/compatibility list only, no hash). The real integrity manifest is
   a separate, signed file (see question 3). See
   [finding 0002](docs/findings/0002-hashlist-and-signed-mediaversion.md).

3. **Integrity/authenticity** — Is there any cryptographic signature covering the map payload? The
   map update's `licenseURL` being empty (unlike firmware, which always has one) is itself a data
   point suggesting maps may be validated differently, or not at all, by the head unit. Status:
   **answered, surprising** — yes: every package file's SHA-256 is recorded in `HashList.ini`,
   whose own SHA-256 is embedded in an S/MIME/PKCS#7-signed `MediaVersion.ini`, signed by a PSA
   code-signing certificate whose subject names "Continental / NAC / 1". The empty `licenseURL`
   did *not* mean weaker integrity checking — it just means no separate license key file is
   needed. See [finding 0002](docs/findings/0002-hashlist-and-signed-mediaversion.md).

4. **Repackaging feasibility** — Starting from a real, valid map pack for a *supported*
   `ecuType`/wave, could its contents be adapted (region selection, metadata) to work for a vehicle
   whose `ecuType` is no longer returned by the backend at all? Status: **narrowed, still open** —
   the central unknown is now specifically *whether the head unit's firmware actually verifies*
   the PKCS#7 signature found in finding 0002 before installing, or only checks structural/
   presence details. If enforced, repackaging without PSA's private key is infeasible for a
   standard install path; if not enforced (or only partially), the `UpdateInfo.xml`
   `EcuCompatibilityList` and `DataList.ini` `Proj` codes become the main things to satisfy
   instead. Not answerable from static analysis alone.

## Findings

See [`docs/findings/`](docs/findings/) for the detailed, dated write-ups:
- [0001 — top-level tar structure and package layout](docs/findings/0001-top-level-structure.md)
- [0002 — per-file SHA-256 manifest, S/MIME-signed and chained to a PSA CA](docs/findings/0002-hashlist-and-signed-mediaversion.md)
