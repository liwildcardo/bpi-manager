from unittest.mock import MagicMock

import pytest

from bpi_vif_manager.lan_ip import LanIpError, format_lan_ipaddr, probe_login, validate_lan_ip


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


@pytest.mark.parametrize(
    "bad",
    ["0.0.0.0", "127.0.0.1", "224.0.0.1", "255.255.255.255", "169.254.1.1", "240.0.0.1"],
)
def test_unusable_address_classes_raise(bad):
    with pytest.raises(ValueError):
        validate_lan_ip(bad, "192.168.1.1")


def test_probe_success_first_try():
    client = MagicMock()
    client.login.return_value = True
    factory = MagicMock(return_value=client)
    sleeps: list[float] = []
    result = probe_login("192.168.2.1", "root", "pw", sleep=sleeps.append, client_factory=factory)
    assert result is client
    factory.assert_called_once_with("192.168.2.1")
    client.login.assert_called_once_with("root", "pw")
    assert sleeps == []


def test_probe_retries_until_success():
    clients = []
    for ok in (False, False, True):
        c = MagicMock()
        c.login.return_value = ok
        clients.append(c)
    factory = MagicMock(side_effect=clients)
    sleeps: list[float] = []
    result = probe_login(
        "192.168.2.1",
        "root",
        "pw",
        timeout_s=10,
        interval_s=2,
        sleep=sleeps.append,
        client_factory=factory,
    )
    assert result is clients[2]
    assert factory.call_count == 3
    assert sleeps == [2, 2]


def test_timeout_raises_lan_ip_error():
    client = MagicMock()
    client.login.return_value = False
    factory = MagicMock(return_value=client)
    sleeps: list[float] = []
    with pytest.raises(LanIpError) as exc:
        probe_login(
            "192.168.2.1",
            "root",
            "pw",
            timeout_s=0.01,
            interval_s=0.01,
            sleep=sleeps.append,
            client_factory=factory,
        )
    assert "192.168.2.1" in str(exc.value)


def test_factory_exception_is_retried():
    factory = MagicMock(side_effect=ConnectionRefusedError("refused"))
    sleeps: list[float] = []
    with pytest.raises(LanIpError):
        probe_login(
            "192.168.2.1",
            "root",
            "pw",
            timeout_s=0.01,
            interval_s=0.01,
            sleep=sleeps.append,
            client_factory=factory,
        )
    assert factory.call_count >= 1


def test_probe_aborts_when_flag_set():
    factory = MagicMock()
    with pytest.raises(LanIpError):
        probe_login(
            "192.168.2.1",
            "root",
            "pw",
            sleep=lambda s: None,
            client_factory=factory,
            should_abort=lambda: True,
        )
    factory.assert_not_called()


def test_format_lan_ipaddr_preserves_cidr():
    assert format_lan_ipaddr("192.168.100.1", "192.168.1.1/24") == "192.168.100.1/24"


def test_format_lan_ipaddr_preserves_non_default_prefix():
    assert format_lan_ipaddr("192.168.100.1", "10.0.0.1/16") == "192.168.100.1/16"


def test_format_lan_ipaddr_accepts_list_value():
    assert format_lan_ipaddr("192.168.100.1", ["192.168.1.1/24"]) == "192.168.100.1/24"


def test_format_lan_ipaddr_falls_back_to_netmask_option():
    assert format_lan_ipaddr("192.168.100.1", "192.168.1.1", "255.255.0.0") == "192.168.100.1/16"


def test_format_lan_ipaddr_defaults_to_24():
    assert format_lan_ipaddr("192.168.100.1", "192.168.1.1") == "192.168.100.1/24"
    assert format_lan_ipaddr("192.168.100.1", None) == "192.168.100.1/24"
    assert format_lan_ipaddr("192.168.100.1", "192.168.1.1/xx") == "192.168.100.1/24"
