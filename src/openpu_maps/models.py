"""Majestic API data model and JSON parsing, ported from openpu's src/core/models.{hpp,cpp}.

See docs/majestic-api.md for the protocol this mirrors.
"""

from __future__ import annotations

import json as _json
import re
from dataclasses import dataclass, field
from enum import Enum


class ParseError(Exception):
    """Raised when a backend JSON document cannot be interpreted."""


class SoftwareType:
    """Software types understood by the Majestic getAvailableUpdate endpoint."""

    FIRMWARE_NAC = "ovip-int-firmware-version"
    FIRMWARE_RCC = "rcc-firmware"
    FIRMWARE_AIO = "aio-firmware"
    CRONY_NAV = "crony2-software-nav"
    CRONY_NONAV = "crony2-software-nonav"
    MAP_EUROPE = "map-eur"
    MAP_CRONY = "crony2-map-western_europe"

    @classmethod
    def all(cls) -> list[str]:
        """All software types, in the order used when probing a new vehicle."""
        return [
            cls.FIRMWARE_NAC,
            cls.FIRMWARE_RCC,
            cls.FIRMWARE_AIO,
            cls.CRONY_NAV,
            cls.CRONY_NONAV,
            cls.MAP_EUROPE,
            cls.MAP_CRONY,
        ]


class HeadUnitType(Enum):
    UNKNOWN = "unknown"
    NAC = "nac"
    RCC = "rcc"
    AIO = "aio"
    CRONY_NAV = "crony_nav"
    CRONY_NONAV = "crony_nonav"


@dataclass
class UpdateInfo:
    software_type: str = ""
    update_id: str = ""
    version: str = ""
    date: str = ""
    url: str = ""  # updateURL (redirects to the CDN)
    license_url: str = ""  # licenseURL (only meaningful for firmware)
    size: int = 0  # bytes, as announced by the backend


@dataclass
class SoftwareEntry:
    software_type: str = ""
    request_result: str = ""
    current_version: str = ""
    updates: list[UpdateInfo] = field(default_factory=list)


@dataclass
class UpdateListResponse:
    request_result: str = ""
    installer_url: str = ""
    vin: str = ""
    software: list[SoftwareEntry] = field(default_factory=list)


@dataclass
class DevicesResponse:
    vin: str = ""
    request_date: str = ""
    ecu_types: list[str] = field(default_factory=list)


@dataclass
class VehicleCheck:
    exists: bool = False
    type: HeadUnitType = HeadUnitType.UNKNOWN
    guide_key: str = ""  # i18n key of the installation guide, may be empty


@dataclass
class AvailableUpdates:
    firmware: UpdateInfo | None = None
    map: UpdateInfo | None = None


@dataclass
class SoftwarePair:
    firmware: str
    map: str | None = None


def software_types_for(head_unit_type: HeadUnitType) -> SoftwarePair:
    """Firmware and (optional) map software types to request for a given head unit."""
    if head_unit_type is HeadUnitType.NAC:
        return SoftwarePair(SoftwareType.FIRMWARE_NAC, SoftwareType.MAP_EUROPE)
    if head_unit_type is HeadUnitType.RCC:
        return SoftwarePair(SoftwareType.FIRMWARE_RCC, SoftwareType.MAP_EUROPE)
    if head_unit_type is HeadUnitType.CRONY_NAV:
        return SoftwarePair(SoftwareType.CRONY_NAV, SoftwareType.MAP_CRONY)
    if head_unit_type is HeadUnitType.CRONY_NONAV:
        return SoftwarePair(SoftwareType.CRONY_NONAV, None)
    # AIO and UNKNOWN fall back to the AIO pair, matching the original app's default branch.
    return SoftwarePair(SoftwareType.FIRMWARE_AIO, SoftwareType.MAP_EUROPE)


def _str(obj: dict, key: str) -> str:
    """String field that may be absent, null, a string or a number."""
    value = obj.get(key)
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return _json.dumps(value)
    if isinstance(value, int | float):
        return str(value)
    return _json.dumps(value)


def _u64(obj: dict, key: str) -> int:
    value = obj.get(key)
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def _parse_object(text: str) -> dict:
    try:
        doc = _json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ParseError("invalid JSON document") from exc
    if not isinstance(doc, dict):
        raise ParseError("invalid JSON document")
    return doc


def parse_update_list(text: str) -> UpdateListResponse:
    doc = _parse_object(text)
    response = UpdateListResponse(
        request_result=_str(doc, "requestResult"),
        installer_url=_str(doc, "installerURL"),
        vin=_str(doc, "vin"),
    )
    for entry in doc.get("software") or []:
        if not isinstance(entry, dict):
            continue
        software_entry = SoftwareEntry(
            software_type=_str(entry, "softwareType"),
            request_result=_str(entry, "updateRequestResult"),
            current_version=_str(entry, "currentSoftwareVersion"),
        )
        for update in entry.get("update") or []:
            if not isinstance(update, dict):
                continue
            software_entry.updates.append(
                UpdateInfo(
                    software_type=software_entry.software_type,
                    update_id=_str(update, "updateId"),
                    version=_str(update, "updateVersion"),
                    date=_str(update, "updateDate"),
                    url=_str(update, "updateURL"),
                    license_url=_str(update, "licenseURL"),
                    size=_u64(update, "updateSize"),
                )
            )
        response.software.append(software_entry)
    return response


def parse_devices(text: str) -> DevicesResponse:
    doc = _parse_object(text)
    response = DevicesResponse(
        vin=_str(doc, "vin"),
        request_date=_str(doc, "requestDate"),
    )
    for device in doc.get("devices") or []:
        if isinstance(device, dict):
            response.ecu_types.append(_str(device, "ecuType"))
    return response


def build_update_request(vin: str, software_types: list[str]) -> str:
    body = {
        "vin": vin,
        "softwareTypes": [{"softwareType": t} for t in software_types],
    }
    return _json.dumps(body)


def ecu_family(ecu_type: str) -> HeadUnitType:
    """Head-unit family from an ECU type string such as "NAC_EU_WAVE4"."""
    prefix = ecu_type.split("_", 1)[0].upper()
    if prefix == "NAC":
        return HeadUnitType.NAC
    if prefix == "RCC":
        return HeadUnitType.RCC
    if prefix == "AIO":
        return HeadUnitType.AIO
    if prefix.startswith("CRONY"):
        return HeadUnitType.CRONY_NAV  # nav/nonav is decided from the available software
    return HeadUnitType.UNKNOWN


def _guide_key_for(ecu_type: str) -> str:
    family = ecu_family(ecu_type)
    if family is HeadUnitType.RCC:
        return "path_guide_rcc"
    if family is HeadUnitType.AIO:
        return "path_guide_aio"
    if family is HeadUnitType.NAC:
        last = ecu_type.rsplit("_", 1)[-1].upper()
        if len(last) == 5 and last.startswith("WAVE") and "1" <= last[4] <= "4":
            return f"path_guide_wave_{last[4]}"
        return "path_guide_wave_default"
    if family in (HeadUnitType.CRONY_NAV, HeadUnitType.CRONY_NONAV):
        for variant in "1234":
            if ecu_type == f"CRONY2_EU_VAR{variant}_WAVE1":
                return f"path_guide_crony_{variant}"
        return ""
    return ""


def classify_vehicle(updates: UpdateListResponse, devices: DevicesResponse) -> VehicleCheck:
    """Reproduces the original vehicle check logic (devices + all-types update probe)."""
    valid = [e for e in devices.ecu_types if e and ecu_family(e) is not HeadUnitType.UNKNOWN]
    if updates.request_result != "OK" or not valid:
        return VehicleCheck()

    result = VehicleCheck(exists=True)
    # A guide link (and therefore a type) is only determined when exactly one valid ECU is present.
    if len(valid) != 1:
        return result
    guide = _guide_key_for(valid[0])
    if not guide:
        return result

    result.guide_key = guide
    result.type = ecu_family(valid[0])
    if result.type is HeadUnitType.CRONY_NAV:
        has_nonav = any(
            s.software_type == SoftwareType.CRONY_NONAV and s.updates and s.updates[0].update_id
            for s in updates.software
        )
        if has_nonav:
            result.type = HeadUnitType.CRONY_NONAV
    return result


def is_http_url(url: str) -> bool:
    """Basic absolute http(s) URL check."""
    if url.startswith("https://"):
        rest = url[len("https://") :]
    elif url.startswith("http://"):
        rest = url[len("http://") :]
    else:
        return False
    match = re.search(r"[/?#]", rest)
    host = rest[: match.start()] if match else rest
    if not host:
        return False
    return not any(c.isspace() for c in host)


def pick_update(response: UpdateListResponse, software_type: str) -> UpdateInfo | None:
    """Usable update of a given software type, if any."""
    entry = next((s for s in response.software if s.software_type == software_type), None)
    if entry is None or entry.request_result != "OK" or not entry.updates:
        return None

    updates = entry.updates
    chosen = updates[0]
    first_date = updates[0].date

    def iso_like(u: UpdateInfo) -> bool:
        return len(u.date) >= 10 and len(u.date) == len(first_date) and u.date[4] == "-" and u.date[7] == "-"

    if len(updates) > 1 and all(iso_like(u) for u in updates):
        chosen = max(updates, key=lambda u: u.date)

    if not is_http_url(chosen.url):
        return None
    return chosen


def select_updates(response: UpdateListResponse, head_unit_type: HeadUnitType) -> AvailableUpdates:
    """Firmware/map updates for a vehicle of the given type."""
    result = AvailableUpdates()
    if response.request_result != "OK" or not response.software:
        return result
    pair = software_types_for(head_unit_type)
    result.firmware = pick_update(response, pair.firmware)
    if pair.map:
        result.map = pick_update(response, pair.map)
    return result
