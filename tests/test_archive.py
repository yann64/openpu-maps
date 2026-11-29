import tarfile
from pathlib import Path

import pytest

from openpu_maps.archive import (
    ArchiveError,
    ArchiveErrorKind,
    extract,
    list_entries,
    payload_size,
    read_update_info,
    verify,
)

from .helpers import make_tar, make_v7_tar


def rcc_like_entries() -> list[tuple[str, bytes | None]]:
    return [
        ("rcc_update/", None),
        ("rcc_update/UpdateInfo.xml", b"<info/>"),
        ("rcc_update/pkg/a.bin", b"x" * 300_000),
        ("rcc_update/pkg/b.txt", b"hello"),
        ("./UpdateInfo.xml", b"<root/>"),
    ]


def test_extraction_skips_update_info_and_keeps_the_tree(tmp_path: Path):
    tar_path = make_tar(tmp_path / "fw.tar", rcc_like_entries())
    usb = tmp_path / "usb"

    extract(tar_path, usb)

    assert (usb / "rcc_update/pkg/b.txt").read_bytes() == b"hello"
    assert (usb / "rcc_update/pkg/a.bin").stat().st_size == 300_000
    assert not (usb / "rcc_update/UpdateInfo.xml").exists()
    assert not (usb / "UpdateInfo.xml").exists()


def test_payload_size_excludes_skipped_entries(tmp_path: Path):
    tar_path = make_tar(tmp_path / "fw.tar", rcc_like_entries())
    assert payload_size(tar_path) == 300_000 + 5


def test_verify_accepts_ustar_gnu_pax_and_v7(tmp_path: Path):
    for fmt in (tarfile.USTAR_FORMAT, tarfile.GNU_FORMAT, tarfile.PAX_FORMAT):
        tar_path = make_tar(tmp_path / f"f{fmt}.tar", rcc_like_entries(), format=fmt)
        verify(tar_path)  # must not raise

    # V7: ustar header with the magic field blanked out (seen in some PSA archives).
    v7 = make_v7_tar(tmp_path / "v7.tar", "file.bin", b"data")
    verify(v7)  # must not raise
    out = tmp_path / "out"
    extract(v7, out)
    assert (out / "file.bin").read_bytes() == b"data"


def test_corrupt_archives_are_reported_as_corrupt(tmp_path: Path):
    tar_path = make_tar(tmp_path / "fw.tar", rcc_like_entries())
    raw = tar_path.read_bytes()

    truncated = tmp_path / "truncated.tar"
    truncated.write_bytes(raw[:100_000])
    with pytest.raises(ArchiveError) as excinfo:
        verify(truncated)
    assert excinfo.value.kind is ArchiveErrorKind.CORRUPT

    garbage = tmp_path / "garbage.tar"
    garbage.write_bytes(b"\x5a" * 4096)
    with pytest.raises(ArchiveError) as excinfo:
        verify(garbage)
    assert excinfo.value.kind is ArchiveErrorKind.CORRUPT

    empty = tmp_path / "empty.tar"
    empty.write_bytes(b"")
    with pytest.raises(ArchiveError):
        verify(empty)


def test_missing_archive_is_an_io_error(tmp_path: Path):
    with pytest.raises(ArchiveError) as excinfo:
        verify(tmp_path / "nope.tar")
    assert excinfo.value.kind is ArchiveErrorKind.IO


class TestPathTraversalAndLinksAreRefused:
    def test_dot_dot(self, tmp_path: Path):
        tar_path = make_tar(tmp_path / "evil.tar", [("ok.txt", b"1"), ("../escape.txt", b"x")])
        with pytest.raises(ArchiveError):
            extract(tar_path, tmp_path / "usb")
        assert not (tmp_path / "escape.txt").exists()

    def test_absolute(self, tmp_path: Path):
        # Unlike libarchive's SECURE_NODOTDOT (which openpu's C++ code relies on to reject an
        # absolute entry outright), Python's tarfile "data" extraction filter normalizes an
        # absolute member name by stripping the leading slash and keeps it *inside* the
        # destination rather than raising. This is still safe (no escape from `usb`), just a
        # different, empirically-verified divergence worth recording (see archive.py docstring).
        absolute_name = str((tmp_path / "abs.txt").resolve())
        with tarfile.open(tmp_path / "abs.tar", "w") as tar:
            info = tarfile.TarInfo(name=absolute_name)
            info.size = 1
            tar.addfile(info, __import__("io").BytesIO(b"x"))
        usb = tmp_path / "usb"
        extract(tmp_path / "abs.tar", usb)
        assert not (tmp_path / "abs.txt").exists()  # never escapes to the literal absolute path
        assert list(usb.rglob("abs.txt"))  # it did land, just safely inside usb/

    def test_symlinks_are_skipped(self, tmp_path: Path):
        tar_path = tmp_path / "link.tar"
        with tarfile.open(tar_path, "w") as tar:
            link = tarfile.TarInfo(name="link")
            link.type = tarfile.SYMTYPE
            link.linkname = "/etc/passwd"
            tar.addfile(link)
            link2 = tarfile.TarInfo(name="link2")
            link2.type = tarfile.SYMTYPE
            link2.linkname = "../.."
            tar.addfile(link2)
            regular = tarfile.TarInfo(name="f.txt")
            regular.size = 2
            tar.addfile(regular, __import__("io").BytesIO(b"ok"))

        usb = tmp_path / "usb"
        extract(tar_path, usb)
        assert not (usb / "link").exists()
        assert not (usb / "link").is_symlink()
        assert (usb / "f.txt").read_bytes() == b"ok"


def test_list_entries_reports_update_info_and_directories(tmp_path: Path):
    tar_path = make_tar(tmp_path / "fw.tar", rcc_like_entries())
    entries = list_entries(tar_path)
    by_name = {e.name: e for e in entries}

    assert by_name["rcc_update"].is_dir
    assert not by_name["rcc_update"].is_update_info
    assert by_name["rcc_update/UpdateInfo.xml"].is_update_info
    assert by_name["rcc_update/UpdateInfo.xml"].is_file
    assert by_name["rcc_update/pkg/a.bin"].size == 300_000


def test_read_update_info_returns_first_match(tmp_path: Path):
    tar_path = make_tar(tmp_path / "fw.tar", rcc_like_entries())
    raw = read_update_info(tar_path)
    assert raw == b"<info/>"  # the first UpdateInfo.xml encountered, under rcc_update/


def test_read_update_info_absent(tmp_path: Path):
    tar_path = make_tar(tmp_path / "noinfo.tar", [("f.txt", b"hello")])
    assert read_update_info(tar_path) is None
