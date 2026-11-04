from unittest.mock import MagicMock

from bpi_vif_manager.wired_manager import WiredManager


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
        "network", "interface", "wcl0_net", {"proto": "dhcp", "device": "wcl0"}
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
