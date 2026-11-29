"""Majestic API client, ported from openpu's src/core/{api_client.*,models.*}."""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum

from .http import HttpMethod, HttpRequest, HttpResponse, NetworkError, Transport
from .models import (
    AvailableUpdates,
    DevicesResponse,
    HeadUnitType,
    ParseError,
    SoftwareType,
    UpdateListResponse,
    VehicleCheck,
    build_update_request,
    classify_vehicle,
    parse_devices,
    parse_update_list,
    select_updates,
    software_types_for,
)
from .vin import is_valid_vin

DEFAULT_DEVICES_URL = "https://api.groupe-psa.com/applications/majesticf/v1/devices/"
DEFAULT_UPDATES_URL = "https://api.groupe-psa.com/applications/majesticf/v1/getAvailableUpdate"
DEFAULT_CLIENT_ID = "20a4cf7c-f5fb-41d5-9175-a6e23b9880e5"


@dataclass
class ApiConfig:
    """Backend endpoints. Defaults are those of the Peugeot build of the official application."""

    devices_url: str = DEFAULT_DEVICES_URL
    updates_url: str = DEFAULT_UPDATES_URL
    client_id: str = DEFAULT_CLIENT_ID

    @classmethod
    def from_environment(cls) -> ApiConfig:
        """Defaults overridden by OPENPU_DEVICES_URL, OPENPU_UPDATES_URL, OPENPU_CLIENT_ID."""
        return cls(
            devices_url=os.environ.get("OPENPU_DEVICES_URL") or DEFAULT_DEVICES_URL,
            updates_url=os.environ.get("OPENPU_UPDATES_URL") or DEFAULT_UPDATES_URL,
            client_id=os.environ.get("OPENPU_CLIENT_ID") or DEFAULT_CLIENT_ID,
        )


class ApiErrorKind(Enum):
    NETWORK = "network"  # no HTTP response (offline, DNS, TLS, timeout)
    SERVER = "server"  # unexpected HTTP status
    BAD_RESPONSE = "bad_response"  # unparsable / unexpected body
    INVALID_VIN = "invalid_vin"  # rejected locally before any request


class ApiError(Exception):
    def __init__(self, kind: ApiErrorKind, status: int, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status


def _with_client_id(url: str, client_id: str) -> str:
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}client_id={client_id}"


def _require_ok(response: HttpResponse, what: str) -> None:
    if not (200 <= response.status < 300):
        raise ApiError(ApiErrorKind.SERVER, response.status, f"{what}: HTTP {response.status}")


def _parse_or_raise(parse, response: HttpResponse, what: str):
    try:
        return parse(response.body.decode("utf-8", "replace"))
    except ParseError as exc:
        raise ApiError(ApiErrorKind.BAD_RESPONSE, response.status, f"{what}: {exc}") from exc


class ApiClient:
    def __init__(self, transport: Transport, config: ApiConfig | None = None) -> None:
        self._transport = transport
        self.config = config or ApiConfig()

    @staticmethod
    def _require_valid_vin(vin: str) -> None:
        if not is_valid_vin(vin):
            raise ApiError(ApiErrorKind.INVALID_VIN, 0, f"invalid VIN: {vin}")

    def _send(self, request: HttpRequest) -> HttpResponse:
        request.headers.append(("Accept", "application/json, text/plain, */*"))
        request.stall_timeout = 30.0
        try:
            return self._transport.perform(request)
        except NetworkError as exc:
            raise ApiError(ApiErrorKind.NETWORK, 0, str(exc)) from exc

    def raw_devices(self, vin: str) -> HttpResponse:
        """Raw call, exposed for diagnostics (openpu-maps raw-devices) and tests."""
        self._require_valid_vin(vin)
        request = HttpRequest(
            method=HttpMethod.GET,
            url=_with_client_id(self.config.devices_url + vin, self.config.client_id),
        )
        return self._send(request)

    def raw_updates(self, vin: str, software_types: list[str]) -> HttpResponse:
        """Raw call, exposed for diagnostics (openpu-maps raw-updates) and tests."""
        self._require_valid_vin(vin)
        request = HttpRequest(
            method=HttpMethod.POST,
            url=_with_client_id(self.config.updates_url, self.config.client_id),
            headers=[("Content-Type", "application/json")],
            body=build_update_request(vin, software_types).encode("utf-8"),
        )
        return self._send(request)

    def check_vehicle(self, vin: str) -> VehicleCheck:
        """Does the VIN exist, and which head unit does it have?

        A 404 on the devices endpoint yields exists=False (not an error).
        """
        devices = self.raw_devices(vin)
        if devices.status == 404:
            return VehicleCheck()
        _require_ok(devices, "devices")
        dev: DevicesResponse = _parse_or_raise(parse_devices, devices, "devices")

        updates = self.raw_updates(vin, SoftwareType.all())
        _require_ok(updates, "getAvailableUpdate")
        parsed: UpdateListResponse = _parse_or_raise(parse_update_list, updates, "getAvailableUpdate")

        return classify_vehicle(parsed, dev)

    def get_updates(self, vin: str, head_unit_type: HeadUnitType) -> AvailableUpdates:
        """Latest firmware / map update for a vehicle whose type is already known."""
        pair = software_types_for(head_unit_type)
        types = [pair.firmware]
        if pair.map:
            types.append(pair.map)
        updates = self.raw_updates(vin, types)
        _require_ok(updates, "getAvailableUpdate")
        parsed: UpdateListResponse = _parse_or_raise(parse_update_list, updates, "getAvailableUpdate")
        return select_updates(parsed, head_unit_type)
