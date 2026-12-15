"""Tests for policy_routing: UCI staging of per-client metric/rule/route sections."""

from unittest.mock import MagicMock, call

from bpi_vif_manager.policy_routing import (
    commit_and_reload,
    stage_metric,
    stage_policy_route,
)


def _client(values: dict) -> MagicMock:
    client = MagicMock()
    client.call.return_value = {"values": values}
    return client


ROUTE_KWARGS = {
    "net_section": "wcl0_net",
    "rule_name": "wcl0_rule",
    "route_name": "wcl0_rt",
    "table_id": 1000,
    "ip": "192.168.88.5",
    "gateway": "192.168.88.1",
}

RULE_VALUES = {
    "src": "192.168.88.5/32",
    "lookup": "1000",
    "priority": "1000",
}

ROUTE_VALUES = {
    "interface": "wcl0_net",
    "target": "0.0.0.0/0",
    "gateway": "192.168.88.1",
    "table": "1000",
}


def test_stage_metric_adds_when_missing() -> None:
    client = _client({"wcl0_net": {"proto": "dhcp"}})
    assert stage_metric(client, "wcl0_net", 1000) is True
    client.uci_set.assert_called_once_with("network", "wcl0_net", {"metric": "1000"})


def test_stage_metric_noop_when_same() -> None:
    client = _client({"wcl0_net": {"proto": "dhcp", "metric": "1000"}})
    assert stage_metric(client, "wcl0_net", 1000) is False
    client.uci_set.assert_not_called()
    client.uci_add.assert_not_called()


def test_stage_policy_route_adds_full_sections() -> None:
    client = _client({"wcl0_net": {"proto": "dhcp"}})
    assert stage_policy_route(client, **ROUTE_KWARGS) is True
    client.uci_add.assert_has_calls(
        [
            call("network", "rule", "wcl0_rule", RULE_VALUES),
            call("network", "route", "wcl0_rt", ROUTE_VALUES),
        ]
    )
    assert client.uci_add.call_count == 2
    client.uci_set.assert_not_called()


def test_stage_policy_route_updates_when_stale() -> None:
    client = _client(
        {
            "wcl0_rule": {
                ".type": "rule",
                "src": "192.168.88.99/32",
                "lookup": "1000",
                "priority": "1000",
            },
            "wcl0_rt": {
                ".type": "route",
                "interface": "wcl0_net",
                "target": "0.0.0.0/0",
                "gateway": "192.168.88.254",
                "table": "1000",
            },
        }
    )
    assert stage_policy_route(client, **ROUTE_KWARGS) is True
    client.uci_set.assert_has_calls(
        [
            call("network", "wcl0_rule", RULE_VALUES),
            call("network", "wcl0_rt", ROUTE_VALUES),
        ]
    )
    client.uci_add.assert_not_called()


def test_stage_policy_route_noop_when_same() -> None:
    client = _client(
        {
            "wcl0_rule": {".type": "rule", **RULE_VALUES},
            "wcl0_rt": {".type": "route", **ROUTE_VALUES},
        }
    )
    assert stage_policy_route(client, **ROUTE_KWARGS) is False
    client.uci_set.assert_not_called()
    client.uci_add.assert_not_called()


def test_stage_policy_route_skips_without_binding() -> None:
    client = _client({"wcl0_net": {"proto": "dhcp"}})
    assert (
        stage_policy_route(client, **{**ROUTE_KWARGS, "ip": "", "gateway": "192.168.88.1"}) is False
    )
    assert (
        stage_policy_route(client, **{**ROUTE_KWARGS, "ip": "192.168.88.5", "gateway": ""}) is False
    )
    client.uci_add.assert_not_called()
    client.uci_set.assert_not_called()


def test_commit_and_reload() -> None:
    client = MagicMock()
    commit_and_reload(client)
    client.uci_commit.assert_called_once_with("network")
    client.call.assert_called_once_with("rc", "init", {"name": "network", "action": "reload"})
