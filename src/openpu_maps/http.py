"""HTTP transport abstraction, ported from openpu's src/core/include/openpu/http.hpp.

ApiClient and Downloader depend on the Transport protocol only, never on `requests` directly, so
tests can substitute a fake transport that replays canned responses with no real sockets.
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol


class HttpMethod(Enum):
    GET = "GET"
    HEAD = "HEAD"
    POST = "POST"


@dataclass
class HttpRequest:
    method: HttpMethod = HttpMethod.GET
    url: str = ""
    headers: list[tuple[str, str]] = field(default_factory=list)
    body: bytes = b""
    follow_redirects: bool = True
    connect_timeout: float = 5.0
    stall_timeout: float = 10.0
    # Optional body sink: when set, each chunk is streamed here instead of being stored in the
    # response. Returning False aborts the transfer.
    on_data: Callable[[bytes], bool] | None = None
    # Called once the status and headers of the *final* response (after redirects) are known.
    # Returning False aborts the transfer before any body is delivered.
    on_headers: Callable[[int, dict[str, str]], bool] | None = None


@dataclass
class HttpResponse:
    status: int = 0
    headers: dict[str, str] = field(default_factory=dict)  # lower-cased names, final response only
    body: bytes = b""
    effective_url: str = ""  # URL after redirects


class NetworkError(Exception):
    """Transport-level failure (DNS, TLS, timeout, connection reset...). Equivalent to status 0."""


class TransferAborted(Exception):
    """Transfer aborted on purpose (by on_data/on_headers returning False, or cancellation)."""


class Transport(Protocol):
    def perform(self, request: HttpRequest) -> HttpResponse: ...


def _trim(s: str) -> str:
    return s.strip()


def _percent_decode(s: str) -> str:
    return urllib.parse.unquote(s, encoding="utf-8", errors="replace")


def _sanitize_filename(name: str) -> str:
    """Refuses names that could escape the target directory."""
    idx = max(name.rfind("/"), name.rfind("\\"))
    if idx != -1:
        name = name[idx + 1 :]
    if name in (".", ".."):
        return ""
    return "".join(c for c in name if ord(c) >= 0x20 and c != "\x7f")


def filename_from_content_disposition(header: str) -> str:
    """Value of the `filename=` parameter of a Content-Disposition header (empty if none).

    Supports `filename="x"`, `filename=x` and RFC 5987 `filename*=UTF-8''x` (preferred).
    """
    lower = header.lower()

    def extract(value_start: int) -> str:
        if value_start < len(header) and header[value_start] == '"':
            end = header.find('"', value_start + 1)
            return header[value_start + 1 : None if end == -1 else end]
        end = header.find(";", value_start)
        return _trim(header[value_start : None if end == -1 else end])

    star = lower.find("filename*=")
    if star != -1:
        value = extract(star + len("filename*="))
        quotes = value.find("''")
        if quotes != -1:
            value = value[quotes + 2 :]
        value = _sanitize_filename(_percent_decode(value))
        if value:
            return value

    plain = lower.find("filename=")
    if plain == -1:
        return ""
    return _sanitize_filename(extract(plain + len("filename=")))


def filename_from_url(url: str) -> str:
    """Last path segment of a URL, without query string or fragment, percent-decoded."""
    cut = re.search(r"[?#]", url)
    path = url[: cut.start()] if cut else url
    scheme_end = path.find("://")
    if scheme_end != -1:
        path_start = path.find("/", scheme_end + 3)
        path = "" if path_start == -1 else path[path_start:]
    slash = path.rfind("/")
    tail = path if slash == -1 else path[slash + 1 :]
    return _sanitize_filename(_percent_decode(tail))


class RequestsTransport:
    """`requests`-based Transport. Honors the standard *_proxy/no_proxy environment variables."""

    def __init__(self, session: object | None = None) -> None:
        import requests

        self._session = session or requests.Session()

    def perform(self, request: HttpRequest) -> HttpResponse:
        from requests.exceptions import RequestException

        try:
            response = self._session.request(
                request.method.value,
                request.url,
                headers=dict(request.headers),
                data=request.body or None,
                allow_redirects=request.follow_redirects,
                stream=True,
                timeout=(request.connect_timeout, request.stall_timeout),
            )
        except RequestException as exc:
            raise NetworkError(str(exc)) from exc

        headers = {k.lower(): v for k, v in response.headers.items()}
        try:
            if request.on_headers is not None and not request.on_headers(response.status_code, headers):
                raise TransferAborted(f"aborted after headers (status {response.status_code})")

            chunks: list[bytes] = []
            try:
                for chunk in response.iter_content(chunk_size=1 << 16):
                    if not chunk:
                        continue
                    if request.on_data is not None:
                        if not request.on_data(chunk):
                            raise TransferAborted("aborted during transfer")
                    else:
                        chunks.append(chunk)
            except RequestException as exc:
                raise NetworkError(str(exc)) from exc
        finally:
            response.close()

        return HttpResponse(
            status=response.status_code,
            headers=headers,
            body=b"".join(chunks),
            effective_url=response.url or request.url,
        )
