# 0002 — Per-file SHA-256 manifest, S/MIME-signed and chained to a PSA code-signing CA

**Date:** 2026-11-29
**Source pack:** same capture as [finding 0001](0001-top-level-structure.md) (`map-eur
21.0.0-r0`, `NAC_EUR_WAVE4`).
**Method:** extracted `HashList.ini` and `MediaHeader/MediaVersion.ini` (both small text files)
with Python's `tarfile`, then **independently recomputed and verified** the hash chain locally —
no payload bytes beyond these two small files and the 872-byte `.ipk` were used.

## Observation: `HashList.ini` is a flat SHA-256 manifest of every package in the pack

Format (one stanza per file, `MEDIA_ROOT`-relative path as the INI section header):
```ini
[$(MEDIA_ROOT)/SWL/<UpdateID>/Data/data-pkg/NAV/MAP/CG-TT-PSA.P6CNS.U-MAP.EUR.NDS-21.0.0_0.ttpkg]
Hash = 8d66ca582d615c2efec7da1b3e861b23ed587093751bcd80b409e75fc7c8fc33
```
15 entries total: the 10 `.ttpkg` files, the `.ipk`, `Packages.gz`, `data.list`, `DataList.ini`,
and (interestingly) the `MAP/` directory itself.

**Verified**: `sha256(map-eur_21.0.0-r0_armv7a.ipk) == d4e9ea5047236e2c0eb501521b8b02b7b69c89fde6f39b95b6a4cf3566915437`,
exactly matching its `HashList.ini` entry. The algorithm is plain, unsalted SHA-256 over the raw
file bytes.

## Observation: the manifest itself is covered by an S/MIME/PKCS#7 signature

`MediaHeader/MediaVersion.ini` is not a plain INI file — it is a full S/MIME signed message
(`Content-Type: multipart/signed; protocol="application/x-pkcs7-signature"`). The signed body
contains:
```ini
[MediaHeader]
MediaVersion=<UpdateID>
MediaCreationDate=20260817185009
Description=21.0.0-r0
LocalEncryptionKeyLocation=
ServerEncryptionKeyURL=
HashListChecksum=9920ab716076bb4f6f22bd0e021f14e3bc67742f2cbb5929ccebf39d4a4d398e
```
**Verified**: `sha256(HashList.ini) == 9920ab716076bb4f6f22bd0e021f14e3bc67742f2cbb5929ccebf39d4a4d398e`,
exactly matching `HashListChecksum`. So the chain is:

```
sha256(each package file)  →  recorded in HashList.ini
sha256(HashList.ini)       →  recorded as HashListChecksum in MediaVersion.ini
MediaVersion.ini           →  signed (PKCS#7/CMS) by a PSA code-signing certificate
```

The attached PKCS#7 signer certificate (decoded from the message's base64 body, not stored
separately) has:
- **Issuer CN**: `PSA - OVIP - Code signing - G1`
- **Subject CN**: `Continental / NAC / 1` — i.e. the *leaf signing certificate's subject names
  the head-unit manufacturer (Continental) and the head-unit family (NAC)*, not a generic PSA
  identity.
- CRL distribution point and CA-issuer URLs both point at `pki.p3cs.com`, PSA's own PKI host.
- The matching `PSA-OVIP-CS-G1.crt`/`.crl` and `PSA-OVIP-G1.crl` are bundled in the archive
  itself (under `Certificates/`), presumably so the head unit can validate the chain offline
  without a network call.

## Relevance

This substantially answers two of [ANALYSIS.md](../../ANALYSIS.md)'s open questions:

- **Question 2 (`UpdateInfo.xml` role)**: confirmed informational-only, as openpu's own
  "always discard it" handling implied — `UpdateInfo.xml` carries no hash/signature itself. The
  *real* integrity manifest is the separate, signed `HashList.ini`/`MediaVersion.ini` pair.
- **Question 3 (integrity/authenticity)**: there **is** a real cryptographic signature chain
  covering the package manifest, contradicting the earlier hypothesis (based only on the empty
  map `licenseURL`) that maps might be validated loosely or not at all. Every package's SHA-256
  is attested, and that attestation is itself digitally signed by a PSA-issued, Continental/NAC-
  scoped certificate.

**Still unknown** (needs further work, not answerable from static analysis of one pack):
- Whether the head unit's firmware actually *verifies* this signature before installing (vs. only
  checking file presence/basic structure) — this is the crux of question 4 (repackaging
  feasibility) and would require either firmware analysis or an on-hardware test, neither done
  here.
- Whether the "Continental / NAC / 1" scoping in the signer certificate is enforced per family
  (would a RCC/Crony head unit reject a NAC-signed package outright, independent of VIN/ecuType?)
  or is just descriptive metadata about who the cert was issued to.
- Whether the same signing key/cert is reused across NAC waves (would need a WAVE2 pack's
  `MediaVersion.ini` to compare — not yet captured).
