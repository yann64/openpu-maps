from pathlib import Path

import pytest

from openpu_maps.cancel import Cancelled, CancelToken
from openpu_maps.download import (
    Downloader,
    DownloadError,
    DownloadErrorKind,
    DownloadOptions,
    DownloadProgress,
)

from .helpers import FakeCdn, make_blob


def fast_options(**overrides) -> DownloadOptions:
    options = DownloadOptions(retry_delay=0.0, progress_interval=0.0)
    for key, value in overrides.items():
        setattr(options, key, value)
    return options


def test_fresh_download_follows_the_redirect_and_names_the_file_after_the_final_url(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(10000)
    downloader = Downloader(cdn, fast_options())

    seen: list[DownloadProgress] = []
    result = downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path, on_progress=seen.append)

    assert result.file == tmp_path / "PSA_fw.tar"
    assert result.size == 10000
    assert not result.already_complete
    assert result.file.read_bytes() == cdn.blob
    assert cdn.ranges[0] == ""  # no Range header for a fresh file
    assert seen
    assert seen[-1].done == 10000
    assert seen[-1].total == 10000


def test_interrupted_download_is_resumed_with_a_range_request(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(10000)
    cdn.drop_after = [3000, 2000]
    downloader = Downloader(cdn, fast_options())

    result = downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path)

    assert result.file.read_bytes() == cdn.blob
    assert cdn.gets == 3
    assert cdn.ranges[0] == ""
    assert cdn.ranges[1] == "bytes=3000-9999"
    assert cdn.ranges[2] == "bytes=5000-9999"
    assert cdn.heads == 3  # re-probed each attempt (signed CDN URLs may expire)


def test_existing_partial_file_from_a_previous_session_is_continued(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(5000)
    (tmp_path / "PSA_fw.tar").write_bytes(cdn.blob[:1234])
    downloader = Downloader(cdn, fast_options())

    progress_log: list[DownloadProgress] = []
    downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path, on_progress=progress_log.append)

    assert (tmp_path / "PSA_fw.tar").read_bytes() == cdn.blob
    assert cdn.ranges[0] == "bytes=1234-4999"
    assert progress_log[-1].resumed_from == 1234


def test_complete_file_is_not_downloaded_again(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(100)
    (tmp_path / "PSA_fw.tar").write_bytes(cdn.blob)
    downloader = Downloader(cdn, fast_options())

    result = downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path)

    assert result.already_complete
    assert cdn.gets == 0


def test_server_without_range_support_file_rewritten_from_the_start(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(4000)
    cdn.supports_range = False
    (tmp_path / "PSA_fw.tar").write_bytes(b"Z" * 1500)  # garbage partial
    downloader = Downloader(cdn, fast_options())

    downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path)

    assert (tmp_path / "PSA_fw.tar").read_bytes() == cdn.blob


def test_larger_local_file_than_announced_is_discarded(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(100)
    (tmp_path / "PSA_fw.tar").write_bytes(b"Z" * 500)
    downloader = Downloader(cdn, fast_options())

    downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path)

    assert (tmp_path / "PSA_fw.tar").read_bytes() == cdn.blob


def test_retries_are_bounded_and_the_partial_file_is_kept(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(10000)
    cdn.drop_after = [1000] * 10  # never completes... but makes progress
    downloader = Downloader(cdn, fast_options(max_retries=2))

    with pytest.raises(DownloadError) as excinfo:
        downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path)
    assert excinfo.value.kind is DownloadErrorKind.NETWORK

    assert cdn.gets == 3
    assert (tmp_path / "PSA_fw.tar").stat().st_size == 3000


def test_http_4xx_is_fatal_no_retry(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(10)
    cdn.head_status = 403
    downloader = Downloader(cdn, fast_options())

    with pytest.raises(DownloadError) as excinfo:
        downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path)
    assert excinfo.value.kind is DownloadErrorKind.HTTP
    assert cdn.heads == 1


def test_cancellation_stops_the_transfer_and_keeps_the_partial_file(tmp_path: Path):
    cdn = FakeCdn()
    cdn.blob = make_blob(10000)
    downloader = Downloader(cdn, fast_options())
    cancel = CancelToken()

    def on_progress(progress: DownloadProgress) -> None:
        if progress.done >= 4000:
            cancel.cancel()

    with pytest.raises(Cancelled):
        downloader.download_resumable(FakeCdn.ENTRY_URL, tmp_path, on_progress=on_progress, cancel=cancel)

    size = (tmp_path / "PSA_fw.tar").stat().st_size
    assert 4000 <= size < 10000


def test_small_download_uses_content_disposition_and_a_temporary_file(tmp_path: Path):
    cdn = FakeCdn()
    downloader = Downloader(cdn, fast_options())

    result = downloader.download_small(FakeCdn.LICENSE_URL, tmp_path)

    assert result.file == tmp_path / "license_0000.key"
    assert result.file.read_bytes() == b"LICENSE-DATA"
    assert len(list(tmp_path.iterdir())) == 1  # no leftover .part

    cdn.license_body = b"CHANGED"
    again = downloader.download_small(FakeCdn.LICENSE_URL, tmp_path, known_name="license_0000.key")
    assert again.already_complete
    assert again.file.read_bytes() == b"LICENSE-DATA"


class LazyLicense:
    """LicenseDownload that first answers with an empty placeholder, like the real backend."""

    def __init__(self, empty_answers: int = 1) -> None:
        self.calls = 0
        self.empty_answers = empty_answers

    def perform(self, request):
        from openpu_maps.http import HttpResponse, TransferAborted

        self.calls += 1
        response = HttpResponse(status=200)
        empty = self.calls <= self.empty_answers
        name = "licenses_1_20261128185520.tar" if empty else "license_ABC.key"
        response.headers["content-disposition"] = f"attachment; filename={name}"
        if request.on_headers is not None and not request.on_headers(response.status, response.headers):
            raise TransferAborted("aborted")
        if not empty and request.on_data is not None:
            if not request.on_data(b"KEY"):
                raise TransferAborted("aborted")
        return response


def test_empty_license_placeholder_is_discarded_and_the_request_repeated(tmp_path: Path):
    server = LazyLicense()
    downloader = Downloader(server, fast_options())

    result = downloader.download_small("https://majestic.test/rest/LicenseDownload?x", tmp_path)

    assert server.calls == 2
    assert result.file.name == "license_ABC.key"
    assert result.file.read_bytes() == b"KEY"
    assert not (tmp_path / "licenses_1_20261128185520.tar").exists()


def test_gives_up_when_the_license_never_arrives(tmp_path: Path):
    server = LazyLicense(empty_answers=100)
    downloader = Downloader(server, fast_options(max_retries=3))

    with pytest.raises(DownloadError):
        downloader.download_small("https://majestic.test/rest/LicenseDownload?x", tmp_path)
    assert server.calls == 4


def test_remaining_time_estimate():
    progress = DownloadProgress(total=1000, resumed_from=200, done=600, elapsed=4.0)
    # 400 bytes in 4 s -> 100 B/s, 400 left
    assert progress.remaining() == pytest.approx(4.0)

    progress.done = 200
    assert progress.remaining() is None
