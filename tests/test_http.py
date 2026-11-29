from openpu_maps.http import filename_from_content_disposition, filename_from_url


def test_filename_from_content_disposition_quoted():
    assert filename_from_content_disposition('attachment; filename="license_0000.key"') == "license_0000.key"


def test_filename_from_content_disposition_unquoted():
    assert filename_from_content_disposition("attachment; filename=license_0000.key") == "license_0000.key"


def test_filename_from_content_disposition_rfc5987_preferred():
    header = "attachment; filename=fallback.tar; filename*=UTF-8''real%20name.tar"
    assert filename_from_content_disposition(header) == "real name.tar"


def test_filename_from_content_disposition_absent():
    assert filename_from_content_disposition("attachment") == ""


def test_filename_from_content_disposition_rejects_path_escape():
    assert filename_from_content_disposition('attachment; filename="../../etc/passwd"') == "passwd"


def test_filename_from_url_basic():
    url = "https://cdn.test/OEM/PSA/MAP/PSA_map-eur_31.0.0.tar?sig=abc"
    assert filename_from_url(url) == "PSA_map-eur_31.0.0.tar"


def test_filename_from_url_percent_decoded():
    assert filename_from_url("https://cdn.test/path/file%20name.tar") == "file name.tar"


def test_filename_from_url_no_path():
    assert filename_from_url("https://cdn.test") == ""
