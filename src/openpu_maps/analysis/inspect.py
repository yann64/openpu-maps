"""Structural inspection of a downloaded tar or already-extracted directory."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .. import archive


@dataclass
class InspectionReport:
    source: str
    entry_count: int = 0
    total_size: int = 0
    extension_histogram: dict[str, int] = field(default_factory=dict)
    largest: list[tuple[str, int]] = field(default_factory=list)
    has_update_info: bool = False
    update_info_preview: str | None = None


def _extension_of(name: str) -> str:
    suffix = PurePosixPath(name).suffix
    return suffix.lower() if suffix else "(none)"


def inspect_path(path: Path, *, largest_count: int = 10, preview_length: int = 2000) -> InspectionReport:
    path = Path(path)
    if path.is_dir():
        return _inspect_directory(path, largest_count=largest_count, preview_length=preview_length)
    return _inspect_tar(path, largest_count=largest_count, preview_length=preview_length)


def _histogram_and_largest(
    histogram: Counter[str], sized: list[tuple[str, int]], largest_count: int
) -> tuple[dict[str, int], list[tuple[str, int]]]:
    sorted_histogram = dict(sorted(histogram.items(), key=lambda kv: kv[1], reverse=True))
    largest = sorted(sized, key=lambda kv: kv[1], reverse=True)[:largest_count]
    return sorted_histogram, largest


def _inspect_tar(path: Path, *, largest_count: int, preview_length: int) -> InspectionReport:
    report = InspectionReport(source=str(path))
    histogram: Counter[str] = Counter()
    sized: list[tuple[str, int]] = []

    for entry in archive.list_entries(path):
        if entry.is_update_info:
            report.has_update_info = True
        if not entry.is_file:
            continue
        report.entry_count += 1
        report.total_size += entry.size
        histogram[_extension_of(entry.name)] += 1
        sized.append((entry.name, entry.size))

    report.extension_histogram, report.largest = _histogram_and_largest(histogram, sized, largest_count)

    if report.has_update_info:
        raw = archive.read_update_info(path)
        if raw is not None:
            report.update_info_preview = raw.decode("utf-8", errors="replace")[:preview_length]
    return report


def _inspect_directory(path: Path, *, largest_count: int, preview_length: int) -> InspectionReport:
    report = InspectionReport(source=str(path))
    histogram: Counter[str] = Counter()
    sized: list[tuple[str, int]] = []
    update_info_path: Path | None = None

    for item in path.rglob("*"):
        if item.is_dir():
            continue
        if item.name == "UpdateInfo.xml":
            report.has_update_info = True
            if update_info_path is None:
                update_info_path = item
        size = item.stat().st_size
        report.entry_count += 1
        report.total_size += size
        histogram[_extension_of(item.name)] += 1
        sized.append((str(item.relative_to(path)), size))

    report.extension_histogram, report.largest = _histogram_and_largest(histogram, sized, largest_count)

    if update_info_path is not None:
        report.update_info_preview = update_info_path.read_text(errors="replace")[:preview_length]
    return report
