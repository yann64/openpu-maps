from openpu_maps.vin import is_valid_vin, normalize_vin


def test_normalize_strips_whitespace_and_uppercases():
    assert normalize_vin(" vf3 abc 123\t") == "VF3ABC123"


def test_valid_vins():
    assert is_valid_vin("VF3ABCDEFGH123456")
    assert is_valid_vin("VR3ABCDEFGH123456")


def test_invalid_vins():
    assert not is_valid_vin("VF3ABCDEFGH12345")  # too short
    assert not is_valid_vin("VF3ABCDEFGH1234567")  # too long
    assert not is_valid_vin("VX3ABCDEFGH123456")  # wrong brand letter
    assert not is_valid_vin("VF4ABCDEFGH123456")  # wrong third character
    assert not is_valid_vin("vf3abcdefgh123456")  # lowercase, not normalized
    assert not is_valid_vin("VF3ABCDEFGH12345!")  # invalid character
