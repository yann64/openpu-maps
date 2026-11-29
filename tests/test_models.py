import pytest

from openpu_maps.models import (
    DevicesResponse,
    HeadUnitType,
    ParseError,
    SoftwareEntry,
    SoftwareType,
    UpdateInfo,
    UpdateListResponse,
    build_update_request,
    classify_vehicle,
    ecu_family,
    parse_devices,
    parse_update_list,
    pick_update,
    select_updates,
    software_types_for,
)


def _devices(*ecu_types: str) -> DevicesResponse:
    return DevicesResponse(ecu_types=list(ecu_types))


def _ok_list() -> UpdateListResponse:
    return UpdateListResponse(request_result="OK")


def test_ecu_family_is_prefix_before_first_underscore():
    assert ecu_family("NAC_EU_WAVE4") is HeadUnitType.NAC
    assert ecu_family("nac_eu_wave2") is HeadUnitType.NAC
    assert ecu_family("RCC_EU") is HeadUnitType.RCC
    assert ecu_family("AIO") is HeadUnitType.AIO
    assert ecu_family("CRONY2_EU_VAR1_WAVE1") is HeadUnitType.CRONY_NAV
    assert ecu_family("BSI_X") is HeadUnitType.UNKNOWN
    assert ecu_family("") is HeadUnitType.UNKNOWN


class TestVehicleClassification:
    def test_nac_waves_map_to_guide_keys(self):
        assert classify_vehicle(_ok_list(), _devices("NAC_EU_WAVE1")).guide_key == "path_guide_wave_1"
        assert classify_vehicle(_ok_list(), _devices("NAC_EU_WAVE4")).guide_key == "path_guide_wave_4"
        check = classify_vehicle(_ok_list(), _devices("NAC_EU"))
        assert check.exists
        assert check.type is HeadUnitType.NAC
        assert check.guide_key == "path_guide_wave_default"

    def test_rcc_and_aio(self):
        check = classify_vehicle(_ok_list(), _devices("BSI", "RCC_EU_W3"))
        assert check.exists
        assert check.type is HeadUnitType.RCC
        assert check.guide_key == "path_guide_rcc"

        check = classify_vehicle(_ok_list(), _devices("AIO_X"))
        assert check.type is HeadUnitType.AIO
        assert check.guide_key == "path_guide_aio"

    def test_crony_nav_vs_nonav_depends_on_available_software(self):
        response = _ok_list()
        assert classify_vehicle(response, _devices("CRONY2_EU_VAR2_WAVE1")).type is HeadUnitType.CRONY_NAV
        assert classify_vehicle(response, _devices("CRONY2_EU_VAR2_WAVE1")).guide_key == "path_guide_crony_2"

        nonav = SoftwareEntry(software_type=SoftwareType.CRONY_NONAV, updates=[UpdateInfo()])
        response.software.append(nonav)
        # An entry without update_id does not count.
        assert classify_vehicle(response, _devices("CRONY2_EU_VAR2_WAVE1")).type is HeadUnitType.CRONY_NAV
        response.software[-1].updates[0].update_id = "1"
        assert classify_vehicle(response, _devices("CRONY2_EU_VAR2_WAVE1")).type is HeadUnitType.CRONY_NONAV

    def test_unknown_crony_variant_exists_but_no_type(self):
        check = classify_vehicle(_ok_list(), _devices("CRONY3_XX"))
        assert check.exists
        assert check.type is HeadUnitType.UNKNOWN

    def test_several_valid_ecus_exists_but_no_type(self):
        check = classify_vehicle(_ok_list(), _devices("NAC_EU_WAVE2", "RCC_EU"))
        assert check.exists
        assert check.type is HeadUnitType.UNKNOWN
        assert check.guide_key == ""

    def test_no_supported_ecu_or_failed_request_does_not_exist(self):
        assert not classify_vehicle(_ok_list(), _devices("BSI")).exists
        assert not classify_vehicle(_ok_list(), _devices()).exists
        ko = UpdateListResponse(request_result="KO")
        assert not classify_vehicle(ko, _devices("RCC_EU")).exists


def test_software_types_requested_per_head_unit():
    assert software_types_for(HeadUnitType.NAC).firmware == SoftwareType.FIRMWARE_NAC
    assert software_types_for(HeadUnitType.RCC).firmware == SoftwareType.FIRMWARE_RCC
    assert software_types_for(HeadUnitType.RCC).map == SoftwareType.MAP_EUROPE
    assert software_types_for(HeadUnitType.CRONY_NAV).map == SoftwareType.MAP_CRONY
    assert software_types_for(HeadUnitType.CRONY_NONAV).map is None
    assert software_types_for(HeadUnitType.UNKNOWN).firmware == SoftwareType.FIRMWARE_AIO


def test_request_body():
    body = build_update_request("VF3ABCDEFGH123456", ["rcc-firmware", "map-eur"])
    assert body == (
        '{"vin": "VF3ABCDEFGH123456", "softwareTypes": '
        '[{"softwareType": "rcc-firmware"}, {"softwareType": "map-eur"}]}'
    )


def test_parse_update_list_fixture(fixture_text):
    response = parse_update_list(fixture_text("updates_rcc.json"))
    assert response.request_result == "OK"
    assert len(response.software) == 2
    assert response.software[0].software_type == "rcc-firmware"
    assert len(response.software[0].updates) == 1
    update = response.software[0].updates[0]
    assert update.update_id == "005000000000000001"
    assert update.size == 8390000000  # given as a string by the backend
    assert update.url.startswith("https://majestic-web.mpsa.com/")

    selected = select_updates(response, HeadUnitType.RCC)
    assert selected.firmware is not None
    assert selected.firmware.version == "23-2I44-1"
    assert "LicenseDownload" in selected.firmware.license_url
    assert selected.map is None  # map-eur entry is not OK


def test_parse_devices_fixture(fixture_text):
    devices = parse_devices(fixture_text("devices_rcc.json"))
    assert len(devices.ecu_types) == 2
    assert devices.ecu_types[1] == "RCC_EU_W3"


def test_parser_robustness():
    with pytest.raises(ParseError):
        parse_update_list("not json")
    with pytest.raises(ParseError):
        parse_update_list("[1,2]")
    with pytest.raises(ParseError):
        parse_devices("")

    response = parse_update_list('{"requestResult":"OK","software":[{"softwareType":"x","update":null},7]}')
    assert len(response.software) == 1
    assert response.software[0].updates == []

    numeric = parse_update_list(
        '{"requestResult":"OK","software":[{"softwareType":"x","updateRequestResult":"OK",'
        '"update":[{"updateId":5,"updateSize":12}]}]}'
    )
    assert numeric.software[0].updates[0].update_id == "5"
    assert numeric.software[0].updates[0].size == 12


class TestUpdateSelection:
    @staticmethod
    def _make(date_url_pairs: list[tuple[str, str]]) -> UpdateListResponse:
        response = _ok_list()
        entry = SoftwareEntry(software_type="rcc-firmware", request_result="OK")
        for date, url in date_url_pairs:
            entry.updates.append(UpdateInfo(date=date, url=url, version=date))
        response.software.append(entry)
        return response

    def test_first_entry_when_dates_are_not_comparable(self):
        response = self._make([("", "https://a/x"), ("2024-01-01", "https://a/y")])
        assert pick_update(response, "rcc-firmware").url == "https://a/x"

    def test_most_recent_iso_date_wins(self):
        response = self._make(
            [("2023-05-01T00:00:00Z", "https://a/old"), ("2024-02-01T00:00:00Z", "https://a/new")]
        )
        assert pick_update(response, "rcc-firmware").url == "https://a/new"

    def test_invalid_url_is_rejected(self):
        assert pick_update(self._make([("", "not-an-url")]), "rcc-firmware") is None
        assert pick_update(self._make([("", "https://")]), "rcc-firmware") is None

    def test_unknown_type(self):
        assert pick_update(self._make([("", "https://a/x")]), "map-eur") is None


def test_real_nac_wave2_response(fixture_text):
    update_list = parse_update_list(fixture_text("real_nac_updates.json"))
    devices = parse_devices(fixture_text("real_nac_devices.json"))

    check = classify_vehicle(update_list, devices)
    assert check.exists
    assert check.type is HeadUnitType.NAC
    assert check.guide_key == "path_guide_wave_2"

    selected = select_updates(update_list, HeadUnitType.NAC)
    assert selected.firmware is not None
    assert selected.firmware.version == "21.08.90.52_NAC-r0"
    assert selected.firmware.size == 2728908800
    assert selected.firmware.license_url != ""
    assert selected.map is not None
    assert selected.map.version == "31.0.0-r0"
    assert selected.map.license_url == ""  # maps come without a license
    assert selected.map.url.startswith("https://download-cde.tomtom.com/")


def test_real_nac_wave4_response_no_firmware_update(fixture_text):
    """Anonymised real capture, 2026-11-29: a vehicle with no firmware update available.

    updateRequestResult can be "No available update", a third value besides "OK"/"KO" not seen
    in earlier fixtures; pick_update must treat it the same as any other non-"OK" result.
    """
    update_list = parse_update_list(fixture_text("real_nac_wave4_updates.json"))
    devices = parse_devices(fixture_text("real_nac_wave4_devices.json"))

    check = classify_vehicle(update_list, devices)
    assert check.exists
    assert check.type is HeadUnitType.NAC
    assert check.guide_key == "path_guide_wave_4"

    selected = select_updates(update_list, HeadUnitType.NAC)
    assert selected.firmware is None  # "No available update", not "OK"
    assert selected.map is not None
    assert selected.map.version == "21.0.0-r0"
    assert selected.map.size == 19021742080
    assert selected.map.license_url == ""
    assert (
        selected.map.url
        == "https://download-cde.tomtom.com/OEM/PSA/MAP/PSA_map-eur_21.0.0-r0-NAC_EUR_WAVE4.tar"
    )
