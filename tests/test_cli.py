from pathlib import Path

from openpu_maps import cli
from openpu_maps.http import HttpResponse

from .helpers import FakeTransport, make_tar

DEVICES_URL = "https://api.groupe-psa.com/applications/majesticf/v1/devices/"


def _devices_response(status: int, body: str) -> HttpResponse:
    return HttpResponse(status=status, body=body.encode("utf-8"))


def test_check_unknown_vehicle(capsys):
    transport = FakeTransport()
    transport.add("GET", DEVICES_URL, _devices_response(404, ""))

    exit_code = cli.main(["check", "VF3ABCDEFGH123456"], transport=transport)

    assert exit_code == 1
    assert "unknown vehicle" in capsys.readouterr().out


def test_check_known_vehicle(capsys, fixture_text):
    transport = FakeTransport()
    transport.add(
        "GET",
        "https://api.groupe-psa.com/applications/majesticf/v1/devices/",
        _devices_response(200, fixture_text("real_nac_devices.json")),
    )
    transport.add(
        "POST",
        "https://api.groupe-psa.com/applications/majesticf/v1/getAvailableUpdate",
        _devices_response(200, fixture_text("real_nac_updates.json")),
    )

    exit_code = cli.main(["check", "VF3ABCDEFGH123456"], transport=transport)

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "head unit = nac" in out
    assert "31.0.0-r0" in out  # map version
    assert "21.08.90.52_NAC-r0" in out  # firmware version


def test_fetch_updates_json(capsys, fixture_text):
    transport = FakeTransport()
    transport.add(
        "GET",
        "https://api.groupe-psa.com/applications/majesticf/v1/devices/",
        _devices_response(200, fixture_text("real_nac_devices.json")),
    )
    transport.add(
        "POST",
        "https://api.groupe-psa.com/applications/majesticf/v1/getAvailableUpdate",
        _devices_response(200, fixture_text("real_nac_updates.json")),
    )

    exit_code = cli.main(["fetch-updates", "VF3ABCDEFGH123456", "--json"], transport=transport)

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "download-cde.tomtom.com" in out


def test_inspect_text_output(tmp_path: Path, capsys):
    tar_path = make_tar(tmp_path / "pack.tar", [("UpdateInfo.xml", b"<info/>"), ("a.bin", b"x" * 10)])

    exit_code = cli.main(["inspect", str(tar_path)])

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "has UpdateInfo.xml: True" in out
    assert "<info/>" in out


def test_inspect_json_output(tmp_path: Path, capsys):
    tar_path = make_tar(tmp_path / "pack.tar", [("a.bin", b"x" * 10)])

    exit_code = cli.main(["inspect", str(tar_path), "--json"])

    out = capsys.readouterr().out
    assert exit_code == 0
    assert '"entry_count": 1' in out


def test_download_requires_map_or_firmware():
    try:
        cli.main(["download", "VF3ABCDEFGH123456"], transport=FakeTransport())
    except SystemExit as exc:
        assert exc.code != 0
    else:
        raise AssertionError("argparse should reject a missing --map/--firmware")
