"""Command-line interface: check, fetch-updates, download, inspect, raw-devices, raw-updates."""

from __future__ import annotations

import argparse
import json as _json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import archive as archive_module
from .analysis.inspect import inspect_path
from .api import ApiClient, ApiConfig, ApiError
from .download import Downloader, DownloadError, DownloadOptions
from .http import RequestsTransport, Transport
from .models import SoftwareType, parse_devices, parse_update_list


def _cmd_check(args: argparse.Namespace, client: ApiClient) -> int:
    check = client.check_vehicle(args.vin)
    if not check.exists:
        print(f"{args.vin}: unknown vehicle")
        return 1
    print(f"{args.vin}: head unit = {check.type.value} (guide: {check.guide_key or 'n/a'})")
    updates = client.get_updates(args.vin, check.type)
    if updates.firmware:
        print(f"  firmware: {updates.firmware.version} ({updates.firmware.size} bytes)")
    else:
        print("  firmware: none available")
    if updates.map:
        print(f"  map:      {updates.map.version} ({updates.map.size} bytes)")
    else:
        print("  map:      none available")
    return 0


def _cmd_fetch_updates(args: argparse.Namespace, client: ApiClient) -> int:
    devices_response = client.raw_devices(args.vin)
    updates_response = client.raw_updates(args.vin, SoftwareType.all())

    if args.json:
        payload = {
            "devices": {
                "status": devices_response.status,
                "body": devices_response.body.decode("utf-8", "replace"),
            },
            "updates": {
                "status": updates_response.status,
                "body": updates_response.body.decode("utf-8", "replace"),
            },
        }
        print(_json.dumps(payload, indent=2))
        return 0

    devices = parse_devices(devices_response.body.decode("utf-8", "replace"))
    updates = parse_update_list(updates_response.body.decode("utf-8", "replace"))
    print(f"vin: {devices.vin or args.vin}")
    print(f"ecu types: {', '.join(devices.ecu_types) or '(none)'}")
    for entry in updates.software:
        print(f"- {entry.software_type}: {entry.request_result}, current={entry.current_version or '(none)'}")
        for update in entry.updates:
            print(f"    {update.version} id={update.update_id} size={update.size} url={update.url}")
    return 0


def _cmd_download(args: argparse.Namespace, client: ApiClient, transport: Transport) -> int:
    check = client.check_vehicle(args.vin)
    if not check.exists:
        print(f"{args.vin}: unknown vehicle", file=sys.stderr)
        return 1
    updates = client.get_updates(args.vin, check.type)
    target = updates.map if args.map else updates.firmware
    if target is None:
        kind = "map" if args.map else "firmware"
        print(f"{args.vin}: no {kind} update available", file=sys.stderr)
        return 1

    downloader = Downloader(transport, DownloadOptions())
    dest_dir = Path(args.dir)

    if target.license_url:
        print(f"downloading license from {target.license_url}", file=sys.stderr)
        license_result = downloader.download_small(target.license_url, dest_dir)
        print(f"license: {license_result.file} ({license_result.size} bytes)", file=sys.stderr)

    def on_progress(progress) -> None:
        pct = (progress.done / progress.total * 100) if progress.total else 0.0
        print(f"\r{progress.done}/{progress.total} bytes ({pct:.1f}%)", end="", file=sys.stderr)

    print(f"downloading {target.url}", file=sys.stderr)
    result = downloader.download_resumable(target.url, dest_dir, on_progress=on_progress)
    print(file=sys.stderr)
    print(f"saved to {result.file} ({result.size} bytes)")
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    path = Path(args.path)
    extract_dir: Path | None = None
    if args.extract:
        extract_dir = Path(args.extract)
        archive_module.extract(path, extract_dir)

    report = inspect_path(path)

    if args.json:
        payload = {
            "source": report.source,
            "entry_count": report.entry_count,
            "total_size": report.total_size,
            "extension_histogram": report.extension_histogram,
            "largest": report.largest,
            "has_update_info": report.has_update_info,
            "update_info_preview": report.update_info_preview,
        }
        print(_json.dumps(payload, indent=2))
    else:
        print(f"source: {report.source}")
        print(f"entries: {report.entry_count}")
        print(f"total size: {report.total_size} bytes")
        print(f"has UpdateInfo.xml: {report.has_update_info}")
        print("extensions:")
        for ext, count in report.extension_histogram.items():
            print(f"  {ext}: {count}")
        print("largest files:")
        for name, size in report.largest:
            print(f"  {size:>14} {name}")
        if report.update_info_preview:
            print("UpdateInfo.xml preview:")
            print(report.update_info_preview)

    if extract_dir is not None:
        print(f"extracted to {extract_dir}")
    return 0


def _cmd_raw_devices(args: argparse.Namespace, client: ApiClient) -> int:
    response = client.raw_devices(args.vin)
    print(f"HTTP {response.status}")
    print(response.body.decode("utf-8", "replace"))
    return 0


def _cmd_raw_updates(args: argparse.Namespace, client: ApiClient) -> int:
    types = args.software_type or SoftwareType.all()
    response = client.raw_updates(args.vin, types)
    print(f"HTTP {response.status}")
    print(response.body.decode("utf-8", "replace"))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="openpu-maps")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check", help="Show the head unit and available updates for a VIN")
    check.add_argument("vin")

    fetch = subparsers.add_parser("fetch-updates", help="Dump the devices and getAvailableUpdate responses")
    fetch.add_argument("vin")
    fetch.add_argument("--json", action="store_true")

    download = subparsers.add_parser("download", help="Download a firmware or map update")
    download.add_argument("vin")
    group = download.add_mutually_exclusive_group(required=True)
    group.add_argument("--map", action="store_true")
    group.add_argument("--firmware", action="store_true")
    download.add_argument("--dir", default=".", help="Destination directory")

    inspect = subparsers.add_parser("inspect", help="Inspect a downloaded tar or extracted directory")
    inspect.add_argument("path")
    inspect.add_argument("--json", action="store_true")
    inspect.add_argument("--extract", help="Also extract the archive into this directory")

    raw_devices = subparsers.add_parser("raw-devices", help="Raw devices/{VIN} response")
    raw_devices.add_argument("vin")

    raw_updates = subparsers.add_parser("raw-updates", help="Raw getAvailableUpdate response")
    raw_updates.add_argument("vin")
    raw_updates.add_argument("--software-type", action="append")

    return parser


def main(argv: Sequence[str] | None = None, *, transport: Transport | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "inspect":
        return _cmd_inspect(args)

    active_transport = transport or RequestsTransport()
    client = ApiClient(active_transport, ApiConfig.from_environment())

    try:
        if args.command == "check":
            return _cmd_check(args, client)
        if args.command == "fetch-updates":
            return _cmd_fetch_updates(args, client)
        if args.command == "download":
            return _cmd_download(args, client, active_transport)
        if args.command == "raw-devices":
            return _cmd_raw_devices(args, client)
        if args.command == "raw-updates":
            return _cmd_raw_updates(args, client)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except DownloadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
