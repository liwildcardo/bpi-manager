from unittest.mock import MagicMock

from bpi_vif_manager.ubus_client import UbusError
from bpi_vif_manager.wired_manager import WiredManager


def _client(values: dict | None = None, dump: list | None = None) -> MagicMock:
    client = MagicMock()

    def call(method, action, args=None):
        if (method, action) == ("uci", "get"):
            return {"values": values or {}}
        if (method, action) == ("network.interface", "dump"):
            return {"interface": dump or []}
        return {}

    client.call.side_effect = call
    return client


def _macvlan_dev(name: str) -> dict:
    return {
        ".type": "device",
        ".name": f"{name}_dev",
        "name": name,
        "type": "macvlan",
        "ifname": "eth1",
        "mode": "private",
        "macaddr": "02:11:22:33:44:55",
    }


def _dump_entry(net: str, ip: str, gateway: str) -> dict:
    entry = {"interface": net, "ipv4-address": [], "route": []}
    if ip:
        entry["ipv4-address"] = [{"address": ip, "mask": 24}]
    if gateway:
        entry["route"] = [
            {"target": "0.0.0.0", "mask": 0, "nexthop": gateway, "source": f"{ip}/32"}
        ]
    return entry


POLICY_RULE_VALUES = {"src": "192.168.88.5/32", "lookup": "1000", "priority": "1000"}
POLICY_ROUTE_VALUES = {
    "interface": "wcl0_net",
    "target": "0.0.0.0/0",
    "gateway": "192.168.88.1",
    "table": "1000",
}


def test_create_client_writes_schema_without_vlan():
    client = MagicMock()
    wm = WiredManager(client)
    wm.create_client(0, None, "02:11:22:33:44:55")
    client.uci_add.assert_any_call(
        "network",
        "device",
        "wcl0_dev",
        {
            "name": "wcl0",
            "type": "macvlan",
            "ifname": "eth1",
            "mode": "private",
            "macaddr": "02:11:22:33:44:55",
        },
    )
    client.uci_add.assert_any_call(
        "network", "interface", "wcl0_net", {"proto": "dhcp", "device": "wcl0", "metric": "1000"}
    )
    client.uci_add.assert_any_call(
        "firewall",
        "zone",
        "wcl0_zone",
        {
            "name": "wcl0",
            "network": "wcl0_net",
            "input": "REJECT",
            "output": "ACCEPT",
            "forward": "REJECT",
        },
    )
    client.uci_commit.assert_not_called()


def test_create_client_vlan_shares_vlan_device():
    client = MagicMock()

    def uci_add(config, type_, name, values=None):
        return name

    client.uci_add.side_effect = uci_add
    wm = WiredManager(client)
    wm.create_client(0, 100, "02:11:22:33:44:55")
    wm.create_client(1, 100, "02:11:22:33:44:66")
    vlan_calls = [c for c in client.uci_add.call_args_list if c.args[2] == "eth1_100"]
    assert len(vlan_calls) == 1
    assert vlan_calls[0].args[3] == {
        "name": "eth1.100",
        "type": "8021q",
        "ifname": "eth1",
        "vid": "100",
    }
    first_dev = [c for c in client.uci_add.call_args_list if c.args[2] == "wcl0_dev"][0]
    assert first_dev.args[3]["ifname"] == "eth1.100"


def test_delete_keeps_vlan_device_until_last():
    client = MagicMock()
    client.call.return_value = {
        "values": {
            "wcl0_dev": {
                ".type": "device",
                ".name": "wcl0_dev",
                "name": "wcl0",
                "type": "macvlan",
                "ifname": "eth1.100",
                "mode": "private",
                "macaddr": "02:11:22:33:44:55",
            },
            "wcl1_dev": {
                ".type": "device",
                ".name": "wcl1_dev",
                "name": "wcl1",
                "type": "macvlan",
                "ifname": "eth1.100",
                "mode": "private",
                "macaddr": "02:11:22:33:44:66",
            },
        }
    }
    wm = WiredManager(client)
    wm.delete_client(0)
    deleted = [c.args[1] for c in client.uci_delete.call_args_list]
    assert "eth1_100" not in deleted
    assert "wcl0_dev" in deleted and "wcl0_net" in deleted and "wcl0_zone" in deleted
    wm.delete_client(1)
    deleted = [c.args[1] for c in client.uci_delete.call_args_list]
    assert "eth1_100" in deleted


def test_discover_existing_parses_network_config():
    client = MagicMock()
    client.call.return_value = {
        "values": {
            "wcl0_dev": {
                ".type": "device",
                ".name": "wcl0_dev",
                "name": "wcl0",
                "type": "macvlan",
                "ifname": "eth1",
                "macaddr": "02:11:22:33:44:55",
            },
            "wcl3_dev": {
                ".type": "device",
                ".name": "wcl3_dev",
                "name": "wcl3",
                "type": "macvlan",
                "ifname": "eth1.100",
                "macaddr": "02:11:22:33:44:66",
            },
            "lan": {".type": "interface", ".name": "lan"},
        }
    }
    wm = WiredManager(client)
    assert wm.discover_existing() == {
        0: {"macaddr": "02:11:22:33:44:55", "vlan_id": None},
        3: {"macaddr": "02:11:22:33:44:66", "vlan_id": 100},
    }


def test_configured_inventory_distinguishes_unavailable_partial_and_empty():
    client = MagicMock()
    client.call.side_effect = [
        {"not_values": {}},
        {
            "values": {
                "wcl0_dev": {
                    ".type": "device",
                    ".name": "wcl0_dev",
                    "type": "macvlan",
                    "ifname": "eth1.100",
                    "macaddr": "02:11:22:33:44:55",
                },
                "wcl1_dev": {
                    ".type": "device",
                    ".name": "wcl1_dev",
                    "type": "macvlan",
                    "ifname": "eth1",
                },
            }
        },
        {"values": {}},
    ]
    wm = WiredManager(client)
    assert wm.get_configured_clients() is None
    partial = wm.get_configured_clients()
    assert [(item.index, item.mac, item.vlan_id) for item in partial.identities] == [
        (0, "02:11:22:33:44:55", 100),
        (1, "", None),
    ]
    assert partial.complete is False
    empty = wm.get_configured_clients()
    assert empty.identities == [] and empty.complete is True


def test_apply_commits_and_reloads():
    client = MagicMock()
    wm = WiredManager(client)
    wm.apply()
    client.uci_commit.assert_any_call("network")
    client.uci_commit.assert_any_call("firewall")
    client.call.assert_any_call("rc", "init", {"name": "network", "action": "reload"})
    client.call.assert_any_call("rc", "init", {"name": "firewall", "action": "reload"})


def test_suppress_disables_wan_and_marks():
    client = MagicMock()
    values = {
        "wan": {".type": "interface", ".name": "wan"},
        "wan6": {".type": "interface", ".name": "wan6"},
    }
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    wm.ensure_wan_suppressed()
    client.uci_set.assert_any_call("network", "wan", {"disabled": "1"})
    client.uci_set.assert_any_call("network", "wan6", {"disabled": "1"})
    client.uci_add.assert_any_call(
        "network", "wcl_meta", "meta", {"wan_disabled_by_tool": "1", "wan6_disabled_by_tool": "1"}
    )
    client.uci_commit.assert_any_call("network")


def test_suppress_skips_user_disabled_wan():
    client = MagicMock()
    values = {"wan": {".type": "interface", ".name": "wan", "disabled": "1"}}
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    wm.ensure_wan_suppressed()
    client.uci_set.assert_not_called()
    client.uci_add.assert_not_called()


def test_suppress_skips_user_disabled_wan6():
    client = MagicMock()
    values = {
        "wan": {".type": "interface", ".name": "wan"},
        "wan6": {".type": "interface", ".name": "wan6", "disabled": "1"},
    }
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    wm.ensure_wan_suppressed()
    client.uci_set.assert_called_once_with("network", "wan", {"disabled": "1"})
    client.uci_add.assert_called_once_with(
        "network", "wcl_meta", "meta", {"wan_disabled_by_tool": "1"}
    )


def test_suppress_is_idempotent_with_marker():
    client = MagicMock()
    values = {
        "meta": {".type": "wcl_meta", ".name": "meta", "wan_disabled_by_tool": "1"},
        "wan": {".type": "interface", ".name": "wan", "disabled": "1"},
    }
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    wm.ensure_wan_suppressed()
    client.uci_set.assert_not_called()


def test_restore_self_heals():
    client = MagicMock()
    values = {
        "meta": {
            ".type": "wcl_meta",
            ".name": "meta",
            "wan_disabled_by_tool": "1",
            "wan6_disabled_by_tool": "1",
        }
    }
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    assert wm.restore_wan_if_ours() is True
    client.uci_set.assert_any_call("network", "wan", {"disabled": "0"})
    client.uci_set.assert_any_call("network", "wan6", {"disabled": "0"})
    client.uci_delete.assert_any_call("network", "meta")
    client.uci_commit.assert_any_call("network")


def test_restore_touches_only_flagged_interfaces():
    client = MagicMock()
    values = {"meta": {".type": "wcl_meta", ".name": "meta", "wan_disabled_by_tool": "1"}}
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    assert wm.restore_wan_if_ours() is True
    client.uci_set.assert_called_once_with("network", "wan", {"disabled": "0"})
    client.uci_delete.assert_any_call("network", "meta")
    client.uci_commit.assert_any_call("network")


def test_restore_without_marker_touches_nothing():
    client = MagicMock()
    client.call.return_value = {"values": {}}
    wm = WiredManager(client)
    assert wm.restore_wan_if_ours() is False
    client.uci_set.assert_not_called()
    client.uci_delete.assert_not_called()


def test_has_wan_marker():
    with_marker = MagicMock()
    with_marker.call.return_value = {
        "values": {
            "meta": {".type": "wcl_meta", ".name": "meta", "wan_disabled_by_tool": "1"},
            "wan": {".type": "interface", ".name": "wan", "disabled": "1"},
        }
    }
    assert WiredManager(with_marker).has_wan_marker() is True
    without_marker = MagicMock()
    without_marker.call.return_value = {
        "values": {"wan": {".type": "interface", ".name": "wan", "disabled": "1"}}
    }
    assert WiredManager(without_marker).has_wan_marker() is False


def _status_client(values, devices, dump):
    client = MagicMock()

    def call(obj, method, params=None):
        if obj == "uci":
            return {"values": values}
        if obj == "network.device":
            return devices[params["name"]]
        if obj == "network.interface":
            return dump
        raise AssertionError(f"unexpected {obj}.{method}")

    client.call.side_effect = call
    return client


_DISCOVER = {
    "wcl0_dev": {
        ".type": "device",
        ".name": "wcl0_dev",
        "name": "wcl0",
        "type": "macvlan",
        "ifname": "eth1",
        "macaddr": "02:11:22:33:44:55",
    },
    "wcl1_dev": {
        ".type": "device",
        ".name": "wcl1_dev",
        "name": "wcl1",
        "type": "macvlan",
        "ifname": "eth1",
        "macaddr": "02:11:22:33:44:66",
    },
}


def test_no_carrier_is_disconnect():
    client = _status_client(
        _DISCOVER,
        {"wcl0": {"carrier": False}, "wcl1": {"carrier": True}},
        {
            "interface": [
                {"interface": "wcl1_net", "ipv4-address": [{"address": "192.168.1.9"}]},
            ]
        },
    )
    wm = WiredManager(client)
    states = {s.index: s for s in wm.get_client_statuses()}
    assert states[0].state == "disconnect"
    assert states[0].ip_address == ""


def test_carrier_with_and_without_ip():
    client = _status_client(
        _DISCOVER,
        {"wcl0": {"carrier": True}, "wcl1": {"carrier": True}},
        {
            "interface": [
                {"interface": "wcl0_net", "ipv4-address": [{"address": "192.168.1.8"}]},
                {"interface": "wcl1_net", "ipv4-address": []},
            ]
        },
    )
    wm = WiredManager(client)
    states = {s.index: s for s in wm.get_client_statuses()}
    assert states[0].state == "online" and states[0].ip_address == "192.168.1.8"
    assert states[1].state == "offline" and states[1].ip_address == ""


def test_missing_device_is_disconnect():
    client = _status_client(
        _DISCOVER,
        {"wcl0": {"carrier": True}},
        {"interface": []},
    )
    wm = WiredManager(client)
    states = {s.index: s for s in wm.get_client_statuses()}
    assert states[1].state == "disconnect"
    assert states[0].state == "offline"  # carrier up, no ip in dump


def test_status_reports_wired_link_speed_as_negotiated_rate():
    """Wired clients have no iw station dump, so the monitor's 协商速率 used to
    be empty for them. `network.device status` reports the Ethernet link
    speed ("1000F") — surface it as link_speed (Mbps)."""
    client = _status_client(
        _DISCOVER,
        {
            "wcl0": {"carrier": True, "speed": "1000F"},
            "wcl1": {"carrier": True, "speed": "unknown"},
        },
        {
            "interface": [
                {"interface": "wcl0_net", "ipv4-address": [{"address": "192.168.1.8"}]},
                {"interface": "wcl1_net", "ipv4-address": [{"address": "192.168.1.9"}]},
            ]
        },
    )
    wm = WiredManager(client)
    states = {s.index: s for s in wm.get_client_statuses()}
    assert states[0].link_speed == 1000
    assert states[1].link_speed is None  # unparseable / unknown -> no invented rate


def test_create_client_stages_metric():
    client = MagicMock()
    wm = WiredManager(client)
    wm.create_client(0, None, "02:11:22:33:44:55")
    client.uci_add.assert_any_call(
        "network", "interface", "wcl0_net", {"proto": "dhcp", "device": "wcl0", "metric": "1000"}
    )


def test_delete_client_removes_policy_sections():
    client = _client(values={})
    wm = WiredManager(client)
    wm.delete_client(0)
    deleted = [c.args[1] for c in client.uci_delete.call_args_list if c.args[0] == "network"]
    assert "wcl0_rule" in deleted and "wcl0_rt" in deleted


def test_delete_client_survives_missing_policy_sections():
    client = _client(values={})
    deleted: list[str] = []

    def uci_delete(config, section, option=None):
        if section in ("wcl0_rule", "wcl0_rt"):
            raise UbusError("Command failed: uci delete (Not found)")
        deleted.append(section)
        return True

    client.uci_delete.side_effect = uci_delete
    wm = WiredManager(client)
    wm.delete_client(0)  # must not raise: rule/rt may be absent (pre-upgrade / never bound)
    assert "wcl0_dev" in deleted and "wcl0_net" in deleted and "wcl0_zone" in deleted


def test_get_client_bindings_parses_dump():
    dump = [
        _dump_entry("wcl0_net", "192.168.88.5", "192.168.88.1"),
        _dump_entry("wcl1_net", "", ""),
        {
            "interface": "wcl2_net",
            "ipv4-address": [{"address": "192.168.88.7", "mask": 24}],
            "route": [],
        },
    ]
    wm = WiredManager(_client(dump=dump))
    assert wm.get_client_bindings() == {0: {"ip": "192.168.88.5", "gateway": "192.168.88.1"}}


def test_ensure_policy_routes_stages_and_commits():
    values = {
        "wcl0_dev": _macvlan_dev("wcl0"),
        "wcl0_net": {"proto": "dhcp", "device": "wcl0"},
    }
    dump = [_dump_entry("wcl0_net", "192.168.88.5", "192.168.88.1")]
    client = _client(values=values, dump=dump)
    wm = WiredManager(client)
    assert wm.ensure_policy_routes() is True
    client.uci_set.assert_any_call("network", "wcl0_net", {"metric": "1000"})
    client.uci_add.assert_any_call("network", "rule", "wcl0_rule", POLICY_RULE_VALUES)
    client.uci_add.assert_any_call("network", "route", "wcl0_rt", POLICY_ROUTE_VALUES)
    client.uci_commit.assert_any_call("network")
    client.call.assert_any_call("rc", "init", {"name": "network", "action": "reload"})


def test_ensure_policy_routes_noop_when_clean():
    values = {
        "wcl0_dev": _macvlan_dev("wcl0"),
        "wcl0_net": {"proto": "dhcp", "device": "wcl0", "metric": "1000"},
        "wcl0_rule": {".type": "rule", **POLICY_RULE_VALUES},
        "wcl0_rt": {".type": "route", **POLICY_ROUTE_VALUES},
    }
    dump = [_dump_entry("wcl0_net", "192.168.88.5", "192.168.88.1")]
    client = _client(values=values, dump=dump)
    wm = WiredManager(client)
    assert wm.ensure_policy_routes() is False
    client.uci_set.assert_not_called()
    client.uci_add.assert_not_called()
    client.uci_commit.assert_not_called()


def test_ensure_policy_routes_backfills_metric_only():
    values = {
        "wcl0_dev": _macvlan_dev("wcl0"),
        "wcl0_net": {"proto": "dhcp", "device": "wcl0"},
        "wcl1_dev": _macvlan_dev("wcl1"),
        "wcl1_net": {"proto": "dhcp", "device": "wcl1"},
    }
    dump = [
        _dump_entry("wcl0_net", "192.168.88.5", "192.168.88.1"),
        _dump_entry("wcl1_net", "", ""),
    ]
    client = _client(values=values, dump=dump)
    wm = WiredManager(client)
    assert wm.ensure_policy_routes() is True
    client.uci_set.assert_any_call("network", "wcl1_net", {"metric": "1001"})
    staged = [c.args[2] for c in client.uci_add.call_args_list]
    assert "wcl1_rule" not in staged and "wcl1_rt" not in staged
