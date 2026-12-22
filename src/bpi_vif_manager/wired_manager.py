"""Virtual wired client UCI schema management via ubus/UCI."""

from __future__ import annotations

import re

from bpi_vif_manager.models import WiredClientStatus
from bpi_vif_manager.policy_routing import commit_and_reload, stage_metric, stage_policy_route
from bpi_vif_manager.ubus_client import UbusClient
from bpi_vif_manager.webapp.report_model import ClientIdentity, ConfiguredInventory

_WCL_DEV_RE = re.compile(r"^wcl(\d+)_dev$")
_WCL_NET_RE = re.compile(r"^wcl(\d+)_net$")
_VLAN_IFNAME_RE = re.compile(r"^eth1\.(\d+)$")
_LINK_SPEED_RE = re.compile(r"^\s*(\d+)")

# Policy-routing table base: client N uses table/priority/metric _TABLE_BASE + N.
_TABLE_BASE = 1000


def _link_speed_mbps(raw: object) -> int | None:
    """Parse netifd's link-speed string (``"1000F"`` full duplex, ``"100H"``
    half duplex, ``"unknown"``) into Mbps; None when it is not a number."""
    match = _LINK_SPEED_RE.match(str(raw or ""))
    return int(match.group(1)) if match else None


class WiredManager:
    """Manages the UCI schema of virtual wired clients (macvlan on the WAN port).

    Schema per client N (spec 5.1): wcl{N}_dev + wcl{N}_net + wcl{N}_zone,
    plus a shared 8021q device eth1_<vid> when VLAN tagging is used.
    create/delete only stage UCI changes; apply() commits and reloads.
    """

    def __init__(self, client: UbusClient) -> None:
        self._client = client
        # Session bookkeeping so staged state stays consistent even before
        # commit: indices removed and not re-created, and vids whose
        # eth1_<vid> node we added and not removed.
        self._deleted_indices: set[int] = set()
        self._staged_vlan_ids: set[int] = set()
        self._staged_identities: dict[int, ClientIdentity] = {}
        self._confirmed_identities: dict[int, ClientIdentity] | None = None
        self._pending_config_change = False
        self._operation_confirmed: dict[int, ClientIdentity] = {}
        self._operation_deleted: set[int] = set()

    def _get_network_values(self) -> dict:
        """Return the `values` dict of the full network UCI config."""
        result = self._client.call("uci", "get", {"config": "network"})
        return result.get("values", {}) if isinstance(result, dict) else {}

    def get_configured_clients(self) -> ConfiguredInventory | None:
        """Project configured wired identities without treating failed reads as empty."""
        try:
            result = self._client.call("uci", "get", {"config": "network"})
        except Exception:
            return None
        if not isinstance(result, dict) or not isinstance(result.get("values"), dict):
            return None
        values = result["values"]
        identities: list[ClientIdentity] = []
        referenced: set[int] = set()
        inventory_complete = True
        for key, entry in values.items():
            if not isinstance(entry, dict):
                inventory_complete = False
                continue
            name = str(entry.get(".name", key))
            dev_match = _WCL_DEV_RE.fullmatch(name)
            if dev_match is not None:
                if entry.get(".type") != "device" or entry.get("type") != "macvlan":
                    inventory_complete = False
                    continue
                index = int(dev_match.group(1))
                referenced.add(index)
                ifname = str(entry.get("ifname", ""))
                vlan_match = _VLAN_IFNAME_RE.fullmatch(ifname)
                if ifname.startswith("eth1.") and vlan_match is None:
                    inventory_complete = False
                identity = ClientIdentity(
                    index,
                    entry.get("macaddr", ""),
                    vlan_id=int(vlan_match.group(1)) if vlan_match else None,
                )
                identities.append(identity)
                if not identity.is_complete:
                    inventory_complete = False
                continue
            net_match = re.fullmatch(r"wcl(\d+)_(?:net|zone|rule|rt)", name)
            if net_match is not None:
                referenced.add(int(net_match.group(1)))
        present = {identity.index for identity in identities}
        if referenced - present:
            inventory_complete = False
        by_index = {identity.index: identity for identity in identities if identity.is_complete}
        if self._pending_config_change:
            allowed = dict(self._confirmed_identities or {})
            for index in self._operation_deleted:
                allowed.pop(index, None)
            allowed.update(self._operation_confirmed)
            confirmed = []
            confirmed_indices: set[int] = set()
            for index, identity in sorted(allowed.items()):
                if index in by_index and by_index[index].mac == identity.mac:
                    confirmed.append(by_index[index])
                    confirmed_indices.add(index)
                else:
                    confirmed.append(identity)
                    if index in self._operation_confirmed:
                        confirmed_indices.add(index)
            return ConfiguredInventory(
                confirmed, complete=False, confirmed_indices=frozenset(confirmed_indices)
            )
        if inventory_complete:
            self._confirmed_identities = by_index
        return ConfiguredInventory(identities, complete=inventory_complete)

    def _vlan_device_exists(self, vlan_id: int) -> bool:
        """Whether the 8021q node eth1_<vid> exists, staged or on the device."""
        if vlan_id in self._staged_vlan_ids:
            return True
        return f"eth1_{vlan_id}" in self._get_network_values()

    @staticmethod
    def _find_wan_marker(values: dict) -> dict | None:
        """Return the wcl_meta marker section entry, or None when absent."""
        for entry in values.values():
            if isinstance(entry, dict) and entry.get(".type") == "wcl_meta":
                return entry
        return None

    def has_wan_marker(self) -> bool:
        """Whether the wcl_meta marker section is present in network UCI."""
        return self._find_wan_marker(self._get_network_values()) is not None

    def create_client(self, index: int, vlan_id: int | None, macaddr: str) -> None:
        """Stage UCI config for one virtual wired client (no commit).

        Adds wcl{N}_dev + wcl{N}_net + wcl{N}_zone. When vlan_id is set and
        the VID has no eth1_<vid> node yet, the 8021q node is created first.
        """
        self._deleted_indices.discard(index)
        self._pending_config_change = True
        self._staged_identities[index] = ClientIdentity(index, macaddr, vlan_id=vlan_id)
        if vlan_id is None:
            ifname = "eth1"
        else:
            ifname = f"eth1.{vlan_id}"
            if not self._vlan_device_exists(vlan_id):
                self._client.uci_add(
                    "network",
                    "device",
                    f"eth1_{vlan_id}",
                    {
                        "name": f"eth1.{vlan_id}",
                        "type": "8021q",
                        "ifname": "eth1",
                        "vid": str(vlan_id),
                    },
                )
                self._staged_vlan_ids.add(vlan_id)

        self._client.uci_add(
            "network",
            "device",
            f"wcl{index}_dev",
            {
                "name": f"wcl{index}",
                "type": "macvlan",
                "ifname": ifname,
                "mode": "private",
                "macaddr": macaddr,
            },
        )
        self._client.uci_add(
            "network",
            "interface",
            f"wcl{index}_net",
            {"proto": "dhcp", "device": f"wcl{index}", "metric": str(_TABLE_BASE + index)},
        )
        self._client.uci_add(
            "firewall",
            "zone",
            f"wcl{index}_zone",
            {
                "name": f"wcl{index}",
                "network": f"wcl{index}_net",
                "input": "REJECT",
                "output": "ACCEPT",
                "forward": "REJECT",
            },
        )

    def delete_client(self, index: int) -> None:
        """Stage removal of one virtual wired client (no commit).

        Deletes the three wcl{N} sections. The shared eth1_<vid> node is
        deleted only when no other client references that VID.
        """
        existing = self.discover_existing()
        vlan_id = existing.get(index, {}).get("vlan_id")

        self._client.uci_delete("network", f"wcl{index}_dev")
        self._client.uci_delete("network", f"wcl{index}_net")
        for section in (f"wcl{index}_rule", f"wcl{index}_rt"):
            try:
                self._client.uci_delete("network", section)
            except Exception:  # noqa: BLE001 - rpcd raises NOT_FOUND for absent sections
                pass  # (pre-upgrade clients / never bound) — deletion must stay idempotent
        self._client.uci_delete("firewall", f"wcl{index}_zone")

        if vlan_id is not None:
            remaining = [
                i
                for i, info in existing.items()
                if i != index and i not in self._deleted_indices and info.get("vlan_id") == vlan_id
            ]
            if not remaining:
                self._client.uci_delete("network", f"eth1_{vlan_id}")
                self._staged_vlan_ids.discard(vlan_id)
        self._deleted_indices.add(index)
        self._staged_identities.pop(index, None)
        self._pending_config_change = True

    def apply(self) -> None:
        """Commit UCI changes and reload network + firewall."""
        self._client.uci_commit("network")
        self._operation_confirmed.update(self._staged_identities)
        self._operation_deleted.update(self._deleted_indices)
        self._client.uci_commit("firewall")
        self._client.call("rc", "init", {"name": "network", "action": "reload"})
        self._client.call("rc", "init", {"name": "firewall", "action": "reload"})
        if self._confirmed_identities is not None:
            for index in self._operation_deleted:
                self._confirmed_identities.pop(index, None)
            self._confirmed_identities.update(self._operation_confirmed)
        self._pending_config_change = False
        self._staged_identities.clear()
        self._deleted_indices.clear()
        self._staged_vlan_ids.clear()
        self._operation_confirmed = {}
        self._operation_deleted = set()

    def discover_existing(self) -> dict[int, dict]:
        """Parse virtual wired clients from the UCI network config.

        Returns {index: {"macaddr": str, "vlan_id": int | None}} for device
        sections named wcl{N}_dev of type macvlan; ifname 'eth1.<vid>' maps to
        vlan_id, anything else to None.
        """
        values = self._get_network_values()
        result: dict[int, dict] = {}
        for key, entry in values.items():
            if not isinstance(entry, dict):
                continue
            name = entry.get(".name", key)
            if not name.startswith("wcl"):
                continue
            if entry.get(".type") != "device" or entry.get("type") != "macvlan":
                continue
            match = _WCL_DEV_RE.match(name)
            if not match:
                continue
            vlan_match = _VLAN_IFNAME_RE.match(entry.get("ifname", ""))
            result[int(match.group(1))] = {
                "macaddr": entry.get("macaddr", ""),
                "vlan_id": int(vlan_match.group(1)) if vlan_match else None,
            }
        return result

    def get_client_statuses(self) -> list[WiredClientStatus]:
        """Return runtime status for every discovered virtual wired client.

        Dual-source tri-state (spec 5.3): carrier from `network.device
        status`, IP from the `network.interface` dump. Mapping: carrier
        false (incl. a failed query or missing device) -> disconnect with
        IP cleared; carrier true with IP -> online; carrier true, no IP ->
        offline.
        """
        dump = self._client.call("network.interface", "dump", {})
        interfaces = dump.get("interface", []) if isinstance(dump, dict) else []
        ip_by_net: dict[str, str] = {}
        for entry in interfaces:
            if not isinstance(entry, dict):
                continue
            addresses = entry.get("ipv4-address") or []
            if addresses and isinstance(addresses[0], dict):
                ip_by_net[entry.get("interface", "")] = addresses[0].get("address", "")

        statuses: list[WiredClientStatus] = []
        for index, info in sorted(self.discover_existing().items()):
            try:
                device = self._client.call("network.device", "status", {"name": f"wcl{index}"})
                carrier = bool(device.get("carrier"))
                link_speed = _link_speed_mbps(device.get("speed"))
            except Exception:
                carrier = False
                link_speed = None
            ip_address = ip_by_net.get(f"wcl{index}_net", "")
            if not carrier:
                state, ip_address = "disconnect", ""
            elif ip_address:
                state = "online"
            else:
                state = "offline"
            statuses.append(
                WiredClientStatus(
                    index=index,
                    macaddr=info["macaddr"],
                    vlan_id=info["vlan_id"],
                    ip_address=ip_address,
                    state=state,
                    link_speed=link_speed,
                )
            )
        return statuses

    def get_client_bindings(self) -> dict[int, dict]:
        """Return DHCP bindings from the network.interface dump.

        Maps client index -> {"ip": str, "gateway": str} for interfaces with
        an IPv4 address and a default-route nexthop; unbound clients are
        absent.
        """
        dump = self._client.call("network.interface", "dump", {})
        interfaces = dump.get("interface", []) if isinstance(dump, dict) else []
        out: dict[int, dict] = {}
        for entry in interfaces:
            if not isinstance(entry, dict):
                continue
            match = _WCL_NET_RE.match(entry.get("interface", ""))
            if not match:
                continue
            addresses = entry.get("ipv4-address") or []
            ip = ""
            if addresses and isinstance(addresses[0], dict):
                ip = addresses[0].get("address", "")
            gateway = ""
            for route in entry.get("route") or []:
                if (
                    isinstance(route, dict)
                    and route.get("target") == "0.0.0.0"
                    and route.get("mask") == 0
                ):
                    gateway = route.get("nexthop", "")
                    break
            if ip and gateway:
                out[int(match.group(1))] = {"ip": ip, "gateway": gateway}
        return out

    def ensure_policy_routes(self) -> bool:
        """Stage per-client metric/rule/route UCI so every client routes
        through its own table and interface; commit+reload once on change.

        Idempotent: clean sections are left untouched (no gratuitous
        network reload). Clients without a DHCP binding only get their
        metric backfilled; rule/route wait for the binding.
        """
        bindings = self.get_client_bindings()
        changed = False
        for index in sorted(self.discover_existing()):
            net = f"wcl{index}_net"
            if stage_metric(self._client, net, _TABLE_BASE + index):
                changed = True
            binding = bindings.get(index)
            if binding and stage_policy_route(
                self._client,
                net_section=net,
                rule_name=f"wcl{index}_rule",
                route_name=f"wcl{index}_rt",
                table_id=_TABLE_BASE + index,
                ip=binding["ip"],
                gateway=binding["gateway"],
            ):
                changed = True
        if changed:
            commit_and_reload(self._client)
        return changed

    def ensure_wan_suppressed(self) -> None:
        """Disable wan/wan6 and mark each change as ours (idempotent).

        Per-interface: each of wan/wan6 is disabled and flagged in the
        marker only when that interface currently exists and is enabled
        (disabled != "1"); a user-disabled or absent interface is never
        touched and never flagged. No marker is written when nothing was
        touched. Marker already present -> no-op.
        """
        values = self._get_network_values()
        if self._find_wan_marker(values) is not None:
            return
        flags: dict[str, str] = {}
        for iface in ("wan", "wan6"):
            section = values.get(iface)
            if isinstance(section, dict) and section.get("disabled") != "1":
                self._client.uci_set("network", iface, {"disabled": "1"})
                flags[f"{iface}_disabled_by_tool"] = "1"
        if not flags:
            return
        self._client.uci_add("network", "wcl_meta", "meta", flags)
        self._client.uci_commit("network")
        self._client.call("rc", "init", {"name": "network", "action": "reload"})

    def restore_wan_if_ours(self) -> bool:
        """Re-enable only the interfaces we flagged and drop the marker.

        Reads the marker's per-interface touch flags (wan_disabled_by_tool /
        wan6_disabled_by_tool) and sets disabled '0' only on flagged
        interfaces, leaving user-disabled interfaces untouched. Returns True
        when the marker was present and removed; returns False with zero
        writes when there is no marker.
        """
        values = self._get_network_values()
        marker = self._find_wan_marker(values)
        if marker is None:
            return False
        for iface in ("wan", "wan6"):
            if marker.get(f"{iface}_disabled_by_tool") == "1":
                self._client.uci_set("network", iface, {"disabled": "0"})
        self._client.uci_delete("network", "meta")
        self._client.uci_commit("network")
        self._client.call("rc", "init", {"name": "network", "action": "reload"})
        return True

    def cleanup_all(self) -> None:
        """Delete every discovered client, restore wan if ours, apply."""
        for index in sorted(self.discover_existing()):
            self.delete_client(index)
        self.restore_wan_if_ours()
        self.apply()
