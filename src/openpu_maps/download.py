"""Resumable download of firmware/map archives and small license downloads.

Ported from openpu's src/core/download.{hpp,cpp}; see docs/majestic-api.md for the protocol.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .cancel import Cancelled as Cancelled  # re-exported for convenience
from .cancel import CancelToken
from .http import (
    HttpMethod,
    HttpRequest,
    NetworkError,
    TransferAborted,
    Transport,
    filename_from_content_disposition,
    filename_from_url,
)


@dataclass
class DownloadProgress:
    total: int = 0  # file size in bytes
    done: int = 0  # bytes on disk
    resumed_from: int = 0  # bytes already present when this session started
    elapsed: float = 0.0  # seconds
    attempt: int = 0  # 0 for the first try, then 1..max_retries

    def remaining(self) -> float | None:
        """Estimated remaining seconds based on this session's throughput (None if unknown)."""
        if self.done >= self.total:
            return 0.0
        transferred = self.done - self.resumed_from if self.done > self.resumed_from else 0
        if transferred == 0 or self.elapsed <= 0.0:
            return None
        rate = transferred / self.elapsed
        return (self.total - self.done) / rate


ProgressCallback = Callable[[DownloadProgress], None]


@dataclass
class DownloadOptions:
    max_retries: int = 5
    connect_timeout: float = 5.0
    stall_timeout: float = 10.0
    retry_delay: float = 2.0
    progress_interval: float = 0.25


class DownloadErrorKind(Enum):
    NETWORK = "network"  # retries exhausted
    HTTP = "http"  # server refused (4xx/5xx on HEAD or GET)
    DISK = "disk"  # local write failure, fatal immediately


class DownloadError(Exception):
    def __init__(self, kind: DownloadErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class DownloadResult:
    file: Path
    size: int
    already_complete: bool = False  # nothing had to be transferred


class _Retryable(Exception):
    """Failure worth another attempt (server hiccup, short read...), unlike DownloadError."""


def _throw_if_cancelled(cancel: CancelToken | None) -> None:
    if cancel is not None and cancel.cancelled():
        raise Cancelled()


def _interruptible_sleep(seconds: float, cancel: CancelToken | None) -> None:
    end = time.monotonic() + seconds
    while True:
        _throw_if_cancelled(cancel)
        remaining = end - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.05, remaining))


def _parse_length(headers: dict[str, str]) -> int | None:
    value = headers.get("content-length")
    if value is None:
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


def _parse_range_start(headers: dict[str, str]) -> int | None:
    """Start offset of a `Content-Range: bytes <start>-<end>/<total>` header."""
    value = headers.get("content-range")
    if value is None:
        return None
    space = value.find(" ")
    dash = value.find("-")
    if space == -1 or dash == -1 or dash < space:
        return None
    try:
        return int(value[space + 1 : dash])
    except ValueError:
        return None


def _file_size_or_zero(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


@dataclass
class _Probe:
    final_url: str
    size: int
    file_name: str


class Downloader:
    def __init__(self, transport: Transport, options: DownloadOptions | None = None) -> None:
        self._transport = transport
        self._options = options or DownloadOptions()

    def _probe(self, url: str) -> _Probe:
        request = HttpRequest(
            method=HttpMethod.HEAD,
            url=url,
            headers=[("Connection", "keep-alive")],
            connect_timeout=self._options.connect_timeout,
            stall_timeout=self._options.stall_timeout,
        )
        response = self._transport.perform(request)

        if 400 <= response.status < 500:
            raise DownloadError(DownloadErrorKind.HTTP, f"HTTP {response.status} for {url}")
        if response.status != 200:
            raise _Retryable(f"HEAD returned HTTP {response.status}")
        length = _parse_length(response.headers)
        if not length:
            raise _Retryable("HEAD response without Content-Length")

        final_url = response.effective_url or url
        content_disposition = response.headers.get("content-disposition")
        file_name = filename_from_content_disposition(content_disposition) if content_disposition else ""
        if not file_name:
            file_name = filename_from_url(final_url)
        if not file_name:
            raise DownloadError(DownloadErrorKind.HTTP, f"cannot determine a file name for {final_url}")
        return _Probe(final_url=final_url, size=length, file_name=file_name)

    def resolve_file_name(self, url: str) -> str:
        """File name a resumable download of `url` will get (HEAD request)."""
        attempt = 0
        while True:
            try:
                return self._probe(url).file_name
            except (NetworkError, _Retryable) as exc:
                if attempt >= self._options.max_retries:
                    raise DownloadError(DownloadErrorKind.NETWORK, str(exc)) from exc
            time.sleep(self._options.retry_delay)
            attempt += 1

    def download_resumable(
        self,
        url: str,
        dest_dir: Path,
        on_progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> DownloadResult:
        """Resumable download of a (large) update archive into `dest_dir`.

        An existing partial file is continued with a Range request. Network failures are
        retried, keeping the partial file. Raises DownloadError or Cancelled.
        """
        dest_dir = Path(dest_dir)
        start = time.monotonic()
        resumed_from: int | None = None
        transferred_something = False

        attempt = 0
        while True:
            _throw_if_cancelled(cancel)
            failure = ""
            try:
                probe = self._probe(url)
                dest_dir.mkdir(parents=True, exist_ok=True)
                path = dest_dir / probe.file_name

                have = _file_size_or_zero(path)
                if have > probe.size:  # stale file from another version: start over
                    path.unlink(missing_ok=True)
                    have = 0
                if resumed_from is None:
                    resumed_from = have

                progress = DownloadProgress(
                    total=probe.size,
                    done=have,
                    resumed_from=resumed_from,
                    attempt=attempt,
                )
                last_report = time.monotonic() - self._options.progress_interval

                # Each callback below binds the current attempt's probe/path/state/progress as
                # default arguments (evaluated now, not when called) rather than closing over
                # the loop variables directly: this is only a style fix (ruff B023) since each
                # callback is in fact only ever invoked synchronously within this same attempt.
                def report(force: bool, progress: DownloadProgress = progress) -> None:
                    nonlocal last_report
                    if on_progress is None:
                        return
                    now = time.monotonic()
                    if not force and now - last_report < self._options.progress_interval:
                        return
                    last_report = now
                    progress.elapsed = now - start
                    on_progress(progress)

                if have == probe.size:
                    report(True)
                    return DownloadResult(path, probe.size, not transferred_something)

                state: dict = {
                    "disk_error": False,
                    "overflow": False,
                    "bad_status": 0,
                    "detail": "",
                    "file": None,
                }

                request = HttpRequest(
                    method=HttpMethod.GET,
                    url=probe.final_url,
                    connect_timeout=self._options.connect_timeout,
                    stall_timeout=self._options.stall_timeout,
                )
                if have > 0:
                    request.headers.append(("Range", f"bytes={have}-{probe.size - 1}"))

                def on_headers(
                    status: int,
                    headers: dict[str, str],
                    have: int = have,
                    probe: _Probe = probe,
                    path: Path = path,
                    state: dict = state,
                    progress: DownloadProgress = progress,
                ) -> bool:
                    length = _parse_length(headers)
                    append = False
                    if status == 206 and have > 0:
                        range_start = _parse_range_start(headers)
                        if (range_start is not None and range_start != have) or (
                            length is not None and length != probe.size - have
                        ):
                            state["bad_status"] = status  # inconsistent partial response
                            return False
                        append = True
                    elif status == 200:
                        # No range support (or fresh download): rewrite the whole file.
                        if length is not None and length != probe.size:
                            state["bad_status"] = status
                            return False
                        progress.done = 0
                    else:
                        state["bad_status"] = status
                        return False
                    try:
                        state["file"] = open(path, "ab" if append else "wb")
                    except OSError as exc:
                        state["disk_error"] = True
                        state["detail"] = f"cannot open {path}: {exc}"
                        return False
                    return True

                def on_data(
                    chunk: bytes,
                    probe: _Probe = probe,
                    path: Path = path,
                    state: dict = state,
                    progress: DownloadProgress = progress,
                ) -> bool:
                    nonlocal transferred_something
                    if cancel is not None and cancel.cancelled():
                        return False
                    if progress.done + len(chunk) > probe.size:
                        state["overflow"] = True
                        return False
                    try:
                        state["file"].write(chunk)
                    except OSError as exc:
                        state["disk_error"] = True
                        state["detail"] = f"write to {path} failed: {exc}"
                        return False
                    progress.done += len(chunk)
                    transferred_something = True
                    report(False, progress)
                    return True

                request.on_headers = on_headers
                request.on_data = on_data

                try:
                    self._transport.perform(request)
                except TransferAborted:
                    if state["file"] is not None:
                        state["file"].close()
                    _throw_if_cancelled(cancel)
                    if state["disk_error"]:
                        raise DownloadError(DownloadErrorKind.DISK, state["detail"]) from None
                    if state["overflow"]:
                        path.unlink(missing_ok=True)
                        raise _Retryable("server sent more data than announced") from None
                    if state["bad_status"] == 416:  # our offset is not satisfiable: restart from scratch
                        path.unlink(missing_ok=True)
                        raise _Retryable("HTTP 416 on range request") from None
                    if 400 <= state["bad_status"] < 500:
                        raise DownloadError(
                            DownloadErrorKind.HTTP, f"HTTP {state['bad_status']} for {probe.final_url}"
                        ) from None
                    raise _Retryable(f"unexpected response (HTTP {state['bad_status']})") from None
                except NetworkError:
                    if state["file"] is not None:
                        try:
                            state["file"].close()
                        except OSError as exc:
                            raise DownloadError(DownloadErrorKind.DISK, f"closing {path}: {exc}") from exc
                    raise

                if state["file"] is not None:
                    try:
                        state["file"].close()
                    except OSError as exc:
                        raise DownloadError(DownloadErrorKind.DISK, f"closing {path}: {exc}") from exc

                report(True)
                if _file_size_or_zero(path) != probe.size:
                    raise _Retryable("incomplete transfer")
                return DownloadResult(path, probe.size, False)
            except (NetworkError, _Retryable) as exc:
                failure = str(exc)

            if attempt >= self._options.max_retries:
                raise DownloadError(
                    DownloadErrorKind.NETWORK,
                    f"giving up after {attempt + 1} attempts: {failure}",
                )
            _interruptible_sleep(self._options.retry_delay, cancel)
            attempt += 1

    def download_small(
        self,
        url: str,
        dest_dir: Path,
        known_name: str | None = None,
        cancel: CancelToken | None = None,
    ) -> DownloadResult:
        """Small download (license file): no resume, named from Content-Disposition.

        If `known_name` exists in `dest_dir` it is reused without any request. The body goes to
        a temporary file renamed on success, so an interrupted transfer never leaves a truncated
        file at the final name.
        """
        dest_dir = Path(dest_dir)
        if known_name:
            existing = dest_dir / known_name
            if existing.is_file():
                return DownloadResult(existing, _file_size_or_zero(existing), True)

        dest_dir.mkdir(parents=True, exist_ok=True)
        tmp = dest_dir / f".openpu-maps-{time.monotonic_ns()}.part"

        attempt = 0
        while True:
            _throw_if_cancelled(cancel)
            state: dict = {"disk_error": False, "bad_status": 0, "file": None}

            request = HttpRequest(
                method=HttpMethod.GET,
                url=url,
                connect_timeout=self._options.connect_timeout,
                stall_timeout=self._options.stall_timeout,
            )

            def on_headers(status: int, _headers: dict[str, str], state: dict = state) -> bool:
                if status != 200:
                    state["bad_status"] = status
                    return False
                try:
                    state["file"] = open(tmp, "wb")
                except OSError:
                    state["disk_error"] = True
                    return False
                return True

            def on_data(chunk: bytes, state: dict = state) -> bool:
                if cancel is not None and cancel.cancelled():
                    return False
                try:
                    state["file"].write(chunk)
                except OSError:
                    state["disk_error"] = True
                    return False
                return True

            request.on_headers = on_headers
            request.on_data = on_data

            failure = ""
            try:
                response = self._transport.perform(request)
                if state["file"] is not None:
                    try:
                        state["file"].close()
                    except OSError as exc:
                        tmp.unlink(missing_ok=True)
                        raise DownloadError(DownloadErrorKind.DISK, f"writing {tmp}: {exc}") from exc

                if _file_size_or_zero(tmp) == 0:
                    # Majestic answers the first LicenseDownload of an update with an empty
                    # placeholder while the license is being generated; the real file comes on a
                    # later call. Never keep an empty file.
                    tmp.unlink(missing_ok=True)
                    if attempt >= self._options.max_retries:
                        raise DownloadError(
                            DownloadErrorKind.HTTP, f"server keeps returning an empty file for {url}"
                        )
                    _interruptible_sleep(self._options.retry_delay * (attempt + 1), cancel)
                    attempt += 1
                    continue

                name = ""
                content_disposition = response.headers.get("content-disposition")
                if content_disposition:
                    name = filename_from_content_disposition(content_disposition)
                if not name:
                    name = filename_from_url(response.effective_url or url)
                if not name and known_name:
                    name = known_name
                if not name:
                    tmp.unlink(missing_ok=True)
                    raise DownloadError(DownloadErrorKind.HTTP, f"cannot determine a file name for {url}")

                final_path = dest_dir / name
                try:
                    tmp.replace(final_path)
                except OSError as exc:
                    tmp.unlink(missing_ok=True)
                    raise DownloadError(DownloadErrorKind.DISK, f"cannot rename to {final_path}") from exc
                return DownloadResult(final_path, _file_size_or_zero(final_path), False)
            except TransferAborted:
                if state["file"] is not None:
                    state["file"].close()
                tmp.unlink(missing_ok=True)
                _throw_if_cancelled(cancel)
                if state["disk_error"]:
                    raise DownloadError(DownloadErrorKind.DISK, f"cannot write {tmp}") from None
                if 400 <= state["bad_status"] < 500:
                    raise DownloadError(
                        DownloadErrorKind.HTTP, f"HTTP {state['bad_status']} for {url}"
                    ) from None
                failure = f"HTTP {state['bad_status']}"
            except NetworkError as exc:
                if state["file"] is not None:
                    state["file"].close()
                tmp.unlink(missing_ok=True)
                failure = str(exc)

            if attempt >= self._options.max_retries:
                raise DownloadError(DownloadErrorKind.NETWORK, f"giving up: {failure}")
            _interruptible_sleep(self._options.retry_delay, cancel)
            attempt += 1
