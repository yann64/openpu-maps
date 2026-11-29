from pathlib import Path

from openpu_maps.analysis.inspect import inspect_path

from .helpers import make_tar


def test_inspect_tar_reports_structure_and_update_info_preview(tmp_path: Path):
    tar_path = make_tar(
        tmp_path / "pack.tar",
        [
            ("UpdateInfo.xml", b"<info version='1'/>"),
            ("region/", None),
            ("region/a.bin", b"x" * 1000),
            ("region/b.bin", b"y" * 10),
            ("readme.txt", b"hello"),
        ],
    )

    report = inspect_path(tar_path)

    assert report.entry_count == 4  # UpdateInfo.xml + a.bin + b.bin + readme.txt (not the dir)
    assert report.total_size == len(b"<info version='1'/>") + 1000 + 10 + len(b"hello")
    assert report.has_update_info
    assert report.update_info_preview == "<info version='1'/>"
    assert report.extension_histogram[".bin"] == 2
    assert report.extension_histogram[".xml"] == 1
    assert report.largest[0] == ("region/a.bin", 1000)


def test_inspect_tar_without_update_info(tmp_path: Path):
    tar_path = make_tar(tmp_path / "pack.tar", [("readme.txt", b"hello")])
    report = inspect_path(tar_path)
    assert not report.has_update_info
    assert report.update_info_preview is None


def test_inspect_directory(tmp_path: Path):
    extracted = tmp_path / "extracted"
    (extracted / "region").mkdir(parents=True)
    (extracted / "UpdateInfo.xml").write_text("<info/>")
    (extracted / "region" / "a.bin").write_bytes(b"z" * 42)

    report = inspect_path(extracted)

    assert report.entry_count == 2
    assert report.total_size == len("<info/>") + 42
    assert report.has_update_info
    assert report.update_info_preview == "<info/>"
    assert report.extension_histogram[".bin"] == 1
