import pytest

from bpi_vif_manager.lan_ip import validate_lan_ip


def test_valid_ip_returns_stripped():
    assert validate_lan_ip(" 192.168.2.1 ", "192.168.1.1") == "192.168.2.1"


def test_invalid_format_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("192.168.1", "192.168.1.1")


def test_empty_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("", "192.168.1.1")


def test_same_as_current_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("192.168.1.1", "192.168.1.1")


def test_ipv6_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("fe80::1", "192.168.1.1")
