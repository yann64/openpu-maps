"""Test doubles and fixtures shared across the test suite.

FakeTransport and FakeCdn implement openpu_maps.http.Transport (structurally — no network, no
sockets), directly porting the test doubles used in openpu's C++ test suite
(tests/test_models.cpp, tests/test_download.cpp) so the same scenarios can be exercised here.
"""

from __future__ import annotations

import io
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

from openpu_maps.http import HttpMethod, HttpRequest, HttpResponse, NetworkError, TransferAborted


def make_tar(
    path: Path,
    entries: list[tuple[str, bytes | None]],
    *,
    format: int = tarfile.USTAR_FORMAT,  # noqa: A002 - mirrors tarfile's own parameter name
) -> Path:
    """Writes a small tar. `content=None` means a directory entry."""
    with tarfile.open(path, "w", format=format) as tar:
        for name, content in entries:
            info = tarfile.TarInfo(name=name)
            if content is None:
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tar.addfile(info)
            else:
                info.size = len(content)
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(content))
    return path


def make_v7_tar(path: Path, name: str, content: bytes) -> Path:
    """A single-entry ustar tar with the magic/version field blanked out, like some PSA archives.

    Mirrors openpu's C++ test (tests/test_archive.cpp, "verify accepts ... v7 (no magic)"):
    build a normal ustar header, then zero the magic+version field and recompute the checksum.
    """
    make_tar(path, [(name, content)], format=tarfile.USTAR_FORMAT)
    data = bytearray(path.read_bytes())
    block = bytearray(data[0:512])
    for i in range(257, 265):  # magic (257-262) + version (263-264)
        block[i] = 0
    for i in range(148, 156):  # blank the checksum field before recomputing it
        block[i] = ord(" ")
    checksum = sum(block)
    block[148:156] = f"{checksum:06o}\0 ".encode("ascii")
    data[0:512] = block
    path.write_bytes(bytes(data))
    return path


@dataclass
class FakeTransport:
    """Maps (method, url-prefix) to a canned HttpResponse. Records every request it receives."""

    responses: dict[tuple[str, str], HttpResponse] = field(default_factory=dict)
    calls: list[HttpRequest] = field(default_factory=list)

    def add(self, method: str, url_prefix: str, response: HttpResponse) -> None:
        self.responses[(method, url_prefix)] = response

    def perform(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(request)
        for (method, prefix), response in self.responses.items():
            if request.method.value == method and request.url.startswith(prefix):
                return response
        raise AssertionError(f"no fake response for {request.method.value} {request.url}")


class FakeCdn:
    """In-memory HTTP server emulating Majestic (redirect) + CDN (Range) behavior."""

    ENTRY_URL = "https://majestic.test/rest/UpdateDownload?updateId=1&uin=0"
    FINAL_URL = "https://cdn.test/BOSCH/RCC_EU/rcc-firmware/PSA_fw.tar?sig=abc"
    LICENSE_URL = "https://majestic.test/rest/LicenseDownload?mediaVersion=1&uin=0"

    def __init__(self) -> None:
        self.blob: bytes = b""
        self.supports_range = True
        # For each of the first N GET requests, drop the connection after this many body bytes.
        self.drop_after: list[int] = []
        self.head_status = 200
        self.get_status = 0  # forced status for GET (0 = normal behavior)
        self.license_body: bytes = b"LICENSE-DATA"
        self.chunk = 1000
        self.heads = 0
        self.gets = 0
        self.ranges: list[str] = []

    def perform(self, request: HttpRequest) -> HttpResponse:
        response = HttpResponse()

        if request.url == self.LICENSE_URL:
            response.status = 200
            response.headers["content-disposition"] = "attachment; filename=license_0000.key"
            response.effective_url = request.url
            self._deliver(request, response, self.license_body)
            return response

        if request.method == HttpMethod.HEAD:
            self.heads += 1
            assert request.url == self.ENTRY_URL
            response.status = self.head_status
            response.effective_url = self.FINAL_URL
            response.headers["content-length"] = str(len(self.blob))
            if request.on_headers is not None:
                request.on_headers(response.status, response.headers)
            return response

        assert request.url == self.FINAL_URL
        index = self.gets
        self.gets += 1
        range_header = ""
        for key, value in request.headers:
            if key == "Range":
                range_header = value
        self.ranges.append(range_header)

        if self.get_status != 0:
            response.status = self.get_status
            self._deliver(request, response, b"error page")
            return response

        start = 0
        if range_header and self.supports_range:
            start = int(range_header[6 : range_header.find("-")])
            response.status = 206
            response.headers["content-range"] = f"bytes {start}-{len(self.blob) - 1}/{len(self.blob)}"
        else:
            response.status = 200

        body = self.blob[start:]
        response.headers["content-length"] = str(len(body))
        limit = self.drop_after[index] if index < len(self.drop_after) else len(body)
        self._deliver(request, response, body, limit)
        return response

    def _deliver(
        self,
        request: HttpRequest,
        response: HttpResponse,
        body: bytes,
        limit: int | None = None,
    ) -> None:
        if request.on_headers is not None and not request.on_headers(response.status, response.headers):
            raise TransferAborted("aborted")
        end = len(body) if limit is None else min(limit, len(body))
        pos = 0
        while pos < end:
            n = min(self.chunk, end - pos)
            chunk = body[pos : pos + n]
            if request.on_data is not None:
                if not request.on_data(chunk):
                    raise TransferAborted("aborted")
            else:
                response.body += chunk
            pos += n
        if end < len(body):
            raise NetworkError("connection reset")


def make_blob(n: int) -> bytes:
    return bytes((ord("a") + (i * 7) % 26) for i in range(n))
