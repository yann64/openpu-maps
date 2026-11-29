# Majestic API (PSA / Stellantis)

Condensed protocol reference, ported for openpu-maps to be self-contained. The protocol itself was
reverse-engineered by the [openpu](https://github.com/yann64/openpu) project from the official
"Peugeot Update" application; see its
[`docs/analysis/API.md`](https://github.com/yann64/openpu/blob/main/docs/analysis/API.md) and
[`docs/analysis/usb-layout.md`](https://github.com/yann64/openpu/blob/main/docs/analysis/usb-layout.md)
for the full write-up. openpu-maps implements its own Python client mirroring this behavior.

No authentication: a fixed application `client_id` is appended as a query parameter on every
call. Other PSA-group brands (Citroën, DS, Opel…) likely use the same backend with a different
`client_id`; `OPENPU_CLIENT_ID`/`OPENPU_DEVICES_URL`/`OPENPU_UPDATES_URL` override the defaults.

| Constant | Value |
|---|---|
| `devices_url` | `https://api.groupe-psa.com/applications/majesticf/v1/devices/` |
| `updates_url` | `https://api.groupe-psa.com/applications/majesticf/v1/getAvailableUpdate` |
| `client_id` | `20a4cf7c-f5fb-41d5-9175-a6e23b9880e5` |
| VIN pattern | `^V[FR]3[A-Z0-9]{14}$` |

## 1. Head units of a vehicle

```
GET {devices_url}{VIN}?client_id=...
```

```json
{ "vin": "...", "requestDate": "...", "devices": [ { "ecuType": "RCC_EU_..." } ] }
```

- **404** means the VIN is unknown (not a transport error).
- `ecuType` prefix (before the first `_`), case-insensitively: `NAC` (+ `WAVE1..4` suffix), `RCC`,
  `AIO`, or a `CRONY...` prefix (first 5 characters) → Crony nav/nonav, decided from the available
  software (see below).

## 2. Available updates

```
POST {updates_url}?client_id=...
Content-Type: application/json

{ "vin": "...", "softwareTypes": [ { "softwareType": "..." } ] }
```

| Head unit | Firmware `softwareType` | Map `softwareType` |
|---|---|---|
| NAC | `ovip-int-firmware-version` | `map-eur` |
| RCC | `rcc-firmware` | `map-eur` |
| AIO (and unknown/default) | `aio-firmware` | `map-eur` |
| Crony (nav) | `crony2-software-nav` | `crony2-map-western_europe` |
| Crony (nonav) | `crony2-software-nonav` | — |

### Response shape

```json
{
  "requestResult": "OK",
  "installerURL": "...",
  "vin": "...",
  "software": [
    {
      "softwareType": "map-eur",
      "updateRequestResult": "OK",
      "currentSoftwareVersion": "...",
      "update": [
        {
          "updateId": "...",
          "updateSize": "10475161600",
          "updateVersion": "...",
          "updateDate": "yyyy-MM-dd HH:mm:ss.S",
          "updateURL": "https://download-cde.tomtom.com/OEM/PSA/MAP/...tar",
          "licenseURL": ""
        }
      ]
    }
  ]
}
```

An update is only used if `requestResult == "OK"`, the entry's `updateRequestResult == "OK"`,
`update` is non-empty and `updateURL` is a valid absolute `http(s)` URL. `update[0]` is used
unless every entry has a comparable ISO-8601-looking date, in which case the most recent one is
used (the original application's own date sort is a no-op on strings).

**NAC maps**: `updateURL` points directly at TomTom's CDN
(`https://download-cde.tomtom.com/OEM/PSA/MAP/PSA_map-eur_<version>-NAC_EUR_WAVE2.tar`), and
`licenseURL` is empty — maps need no license, unlike firmware.

## 3. Downloads

| URL | Role |
|---|---|
| `.../UpdateDownload?updateId=&uin=&type=fw` | redirects to a CDN URL (last path segment is the file name) |
| `.../LicenseDownload?mediaVersion=&uin=` | license file, named via `Content-Disposition` |

### Resumable download (firmware/map)

1. `HEAD` the URL (following redirects); require a 200 with a non-zero `Content-Length` — this
   gives the total size and the final (CDN) URL.
2. An existing local file's size (`have`) is reused; `have >= total` means it is already complete.
3. `GET` the final URL with `Range: bytes=<have>-<total-1>`, expecting a 206 whose
   `Content-Range`/length matches. A 200 (no Range support) or a mismatched length discards any
   partial file and retries without Range.
4. A stall of ~10 s with no data is treated as a failure and retried; the HEAD probe (and
   therefore the final CDN URL, which may be signed/expiring) is repeated on every retry. Retries
   are bounded (5 by default); a disk error is fatal immediately; an HTTP 4xx is fatal, no retry.

### Small download (license)

No resume. The response is written to a temporary file and renamed on success, so an interrupted
transfer never leaves a truncated file at the final name. A known existing file is reused without
any request. **The license may be generated asynchronously**: the first call can return a 200
with an empty body (named like `licenses_<updateId>_<timestamp>.tar`); this must be discarded and
retried with increasing backoff rather than treated as a successful (but empty) download.

## 4. Notes

- JSON string fields may escape `=`/`&` as `=`/`&`; a standard JSON decoder already
  un-escapes these.
- No special HTTP headers are required; HTTP/1.1 is sufficient.
- An unknown VIN returns 404 with an HTML body on the devices endpoint.
- `updateRequestResult` is not just `"OK"`/`"KO"`: a real capture (2026-11-29, NAC WAVE4 vehicle
  with no firmware update offered) returned `"No available update"` for the firmware entry, with
  an `update` array containing a single all-empty placeholder object rather than being empty.
  Treat anything other than exactly `"OK"` as "no usable update" (see
  `tests/fixtures/real_nac_wave4_updates.json`) — don't special-case `"KO"`.
