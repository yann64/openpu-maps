"""Tar inspection/extraction, using stdlib tarfile instead of openpu's libarchive binding.

Ported behavior from openpu's src/core/archive.{hpp,cpp}: update/map packages are plain
uncompressed tar (ustar/pax/gnu, sometimes magic-less V7); any entry whose *basename* is
"UpdateInfo.xml" is metadata, not payload. Unlike openpu (which always discards it before writing
to a USB stick), openpu-maps specifically wants to *read* it (see read_update_info), since it is
the first candidate for actual map-pack internal structure.
"""

from __future__ import annotations

import tarfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PurePosixPath


class ArchiveErrorKind(Enum):
    CORRUPT = "corrupt"
    IO = "io"


class ArchiveError(Exception):
    def __init__(self, kind: ArchiveErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class ArchiveEntryInfo:
    name: str
    size: int
    is_dir: bool
    is_file: bool
    is_update_info: bool


def is_update_info(name: str) -> bool:
    return PurePosixPath(name.replace("\\", "/")).name == "UpdateInfo.xml"


def _open_tar(path: Path) -> tarfile.TarFile:
    # mode "r:" forces the "no filter" (uncompressed) reader, matching
    # archive_read_support_filter_none: a compressed tar must fail, like the real packages.
    try:
        return tarfile.open(path, mode="r:")
    except FileNotFoundError as exc:
        raise ArchiveError(ArchiveErrorKind.IO, f"{path}: {exc}") from exc
    except PermissionError as exc:
        raise ArchiveError(ArchiveErrorKind.IO, f"{path}: {exc}") from exc
    except tarfile.ReadError as exc:
        raise ArchiveError(ArchiveErrorKind.CORRUPT, f"{path.name}: {exc}") from exc


def list_entries(path: Path) -> list[ArchiveEntryInfo]:
    path = Path(path)
    entries: list[ArchiveEntryInfo] = []
    with _open_tar(path) as tar:
        try:
            for member in tar:
                entries.append(
                    ArchiveEntryInfo(
                        name=member.name,
                        size=member.size if member.isfile() else 0,
                        is_dir=member.isdir(),
                        is_file=member.isfile(),
                        is_update_info=is_update_info(member.name),
                    )
                )
        except tarfile.ReadError as exc:
            raise ArchiveError(ArchiveErrorKind.CORRUPT, f"{path.name}: {exc}") from exc
    return entries


def payload_size(path: Path) -> int:
    """Sum of regular-file sizes, excluding UpdateInfo.xml entries."""
    return sum(e.size for e in list_entries(path) if e.is_file and not e.is_update_info and e.size > 0)


def verify(path: Path) -> None:
    """Walks every member, reading its data fully, to detect truncation/corruption."""
    path = Path(path)
    entry_count = 0
    with _open_tar(path) as tar:
        try:
            for member in tar:
                entry_count += 1
                if member.isfile():
                    extracted = tar.extractfile(member)
                    if extracted is not None:
                        while extracted.read(1 << 20):
                            pass
        except (tarfile.ReadError, OSError) as exc:
            raise ArchiveError(ArchiveErrorKind.CORRUPT, f"{path.name}: {exc}") from exc
    if entry_count == 0:
        raise ArchiveError(ArchiveErrorKind.CORRUPT, f"{path.name}: empty archive")


def extract(path: Path, dest: Path, *, skip_update_info: bool = True) -> None:
    """Extracts below `dest`. UpdateInfo.xml is skipped by default; symlinks/specials never
    land on disk (neither can a FAT32 destination hold them, nor is one ever part of a real
    update); a `..`-escaping path is refused via tarfile's "data" extraction filter (raises
    ArchiveError). An absolute path is *not* refused the way openpu's C++/libarchive code does:
    empirically, tarfile's "data" filter instead strips the leading slash and keeps the entry
    inside `dest` (verified in tests/test_archive.py) — still safe (no escape), just a different
    outcome than an outright rejection.
    """
    path = Path(path)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    dest = dest.resolve()

    with _open_tar(path) as tar:
        try:
            members = tar.getmembers()
        except tarfile.ReadError as exc:
            raise ArchiveError(ArchiveErrorKind.CORRUPT, f"{path.name}: {exc}") from exc

        selected = []
        for member in members:
            if skip_update_info and is_update_info(member.name):
                continue
            if not (member.isfile() or member.isdir()):
                continue
            selected.append(member)

        try:
            tar.extractall(dest, members=selected, filter="data")
        except tarfile.FilterError as exc:
            raise ArchiveError(ArchiveErrorKind.CORRUPT, f"unsafe path in archive: {exc}") from exc
        except tarfile.ReadError as exc:
            raise ArchiveError(ArchiveErrorKind.CORRUPT, f"{path.name}: {exc}") from exc


def read_update_info(path: Path) -> bytes | None:
    """Raw bytes of the first UpdateInfo.xml found in the archive, if any."""
    path = Path(path)
    with _open_tar(path) as tar:
        for member in tar.getmembers():
            if member.isfile() and is_update_info(member.name):
                extracted = tar.extractfile(member)
                if extracted is not None:
                    return extracted.read()
    return None
