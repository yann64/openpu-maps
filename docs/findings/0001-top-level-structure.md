# 0001 — Top-level tar structure and package layout

**Date:** 2026-11-29
**Source pack:** `map-eur` version `21.0.0-r0`, `ecuType = NAC_EUR_WAVE4`, 19,021,742,080 bytes,
downloaded from `https://download-cde.tomtom.com/OEM/PSA/MAP/PSA_map-eur_21.0.0-r0-NAC_EUR_WAVE4.tar`.
**Method:** `openpu-maps inspect --json` on the full tar, then extracting and reading only the small
(<5 KB) metadata files with Python's `tarfile` — the ten multi-GB `.ttpkg` payloads were listed
(name/size) but not opened.

## Observation: directory layout

```
UpdateInfo.xml                                          (369 B, at the tar root)
SWL/<UpdateID>/
├── Certificates/
│   ├── PSA-OVIP-CS-G1.crt                               (leaf-issuing CA certificate)
│   ├── PSA-OVIP-CS-G1.crl
│   └── PSA-OVIP-G1.crl
├── Data/
│   ├── DataList.ini                                     (install script, see below)
│   ├── data.list                                        (opkg-style control stanza)
│   ├── data-pkg/NAV/MAP/
│   │   ├── CG-TT-PSA.P6CNS.U-MAP.EUR.NDS-21.0.0_{0,1}.ttpkg            (2 files, ~1.9 GB each)
│   │   └── CG-TT-PSA.P6CNS.U-mMAPPUR.PIN.NAV.EUR.MIX.NDS-21.0.1_{0..7}.ttpkg (8 files, ~1.2-2.1 GB each)
│   └── packages/
│       ├── Packages.gz                                  (347 B, opkg feed index)
│       └── map-eur_21.0.0-r0_armv7a.ipk                  (872 B — a *stub* package, see below)
├── HashList.ini                                          (per-file SHA-256, see finding 0002)
└── MediaHeader/
    └── MediaVersion.ini                                  (S/MIME-signed, see finding 0002)
```

`<UpdateID>` is the numeric `updateId` from the Majestic API response (`002315011786985407` for
this capture).

## Observation: the map data is NDS, wrapped in a TomTom `.ttpkg` container

The ten large files are named `*.NDS-<version>_<N>.ttpkg`. **NDS (Navigation Data Standard)** is
an existing, cross-vendor industry standard for automotive map databases (maintained by the NDS
Association); TomTom is a known NDS member/contributor. This means the *base* map data format is
not a TomTom-only secret format — it's a documented standard, wrapped in a `.ttpkg` container
whose outer framing is TomTom-specific. Two distinct NDS products are present:
- `MAP.EUR.NDS-21.0.0` (2 parts): the base European map.
- `mMAPPUR.PIN.NAV.EUR.MIX.NDS-21.0.1` (8 parts, "PUR"/"PIN"/"MIX" — likely "purchase"/POI/"mixed
  content" naming, not yet confirmed): a larger, separately-versioned companion dataset.

This directly informs [ANALYSIS.md question 1](../../ANALYSIS.md) (format scope): the underlying
map format itself is a known standard rather than fully proprietary, which is good news for
feasibility *if* the packaging/validation around it (see finding 0002) can be satisfied.

## Observation: the install flow is opkg + a TomTom-specific loader, not implemented in this pack

- `Data/data.list` is a standard **opkg/ipk control stanza** (`Package:`, `Version:`,
  `Architecture: armv7a`, `License: Continental-Proprietary`, ...) — confirming the head unit
  runs an embedded-Linux package manager (opkg), and that "Continental" (the head-unit
  manufacturer) licenses this control metadata, not necessarily the map data itself.
- The actual `.ipk` file is only 872 bytes — far too small to carry map data. It is a *trigger*
  package: installing it runs a postinst/script step that hands off to the TomTom-specific
  loader described below. The real payload lives in the `.ttpkg` files, referenced by path, not
  bundled inside the `.ipk`.
- `Data/DataList.ini`'s `[OrderingScript]` and `[map-eur-<UpdateID>]` sections contain the actual
  install script run by the head unit's update agent:
  ```
  LOAD_ECU_BLOCK com.tomtom.swl.IMapModuleLoader /com/tomtom/swl 3 $(MEDIA_ROOT)/.../MAP/
  ```
  This calls into a component (`com.tomtom.swl.IMapModuleLoader`) that must already exist on the
  head unit's firmware — it is not shipped in this update. The `.ttpkg`/NDS parsing logic
  therefore lives in firmware already present on supported vehicles, not in the downloaded pack.
- The `[Common]` section of `DataList.ini` lists `Hw = *` (wildcard hardware match) alongside
  13 `Proj`/`Proj1..13` hex codes — these look like PSA-internal vehicle/platform project codes
  rather than `ecuType` strings, suggesting this single map release is shared across many vehicle
  platforms within the NAC family, not hand-tailored per VIN or per exact ECU variant.

## Relevance

- Answers part of [ANALYSIS.md question 1](../../ANALYSIS.md): the map payload format (NDS) is a
  known standard, and the wrapping/installation metadata (`DataList.ini`, opkg stanza) is
  generic infrastructure already present on supported head units, not something this project
  needs to reverse-engineer from scratch.
- Raises a new, more specific question for later: what exactly distinguishes a WAVE2 pack from a
  WAVE4 pack structurally (same `.ttpkg`/NDS framing, different firmware component versions)? Not
  yet investigated — would need a second real pack for a different wave to compare.
