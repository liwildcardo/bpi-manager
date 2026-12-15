"""Per-client policy routing UCI staging (metric + rule/route sections).

Each virtual wired/wireless client gets its own routing table so no two
clients ever fight over the shared default route: a `rule` section sends
the client's source IP to its table, a `route` section holds that table's
default route (tied to the logical interface, so netifd drops it when the
interface goes down), and a unique `metric` keeps the main table's DHCP
default routes from overwriting each other. Pure UCI: staged here,
committed by the caller, cleaned up with the client's own sections.
"""

from __future__ import annotations

from bpi_vif_manager.ubus_client import UbusClient


def _network_values(client: UbusClient) -> dict:
    result = client.call("uci", "get", {"config": "network"})
    return result.get("values", {}) if isinstance(result, dict) else {}


def stage_metric(client: UbusClient, net_section: str, metric: int) -> bool:
    """Stage the unique default-route metric on a client's interface section.

    Returns True when a change was staged (uci_set called); False when the
    section is absent or the metric is already correct.
    """
    section = _network_values(client).get(net_section)
    if not isinstance(section, dict):
        return False
    desired = str(metric)
    if section.get("metric") == desired:
        return False
    client.uci_set("network", net_section, {"metric": desired})
    return True


def stage_policy_route(
    client: UbusClient,
    *,
    net_section: str,
    rule_name: str,
    route_name: str,
    table_id: int,
    ip: str,
    gateway: str,
) -> bool:
    """Stage one client's rule + table route sections; True if anything staged.

    Requires the DHCP binding: without a client IP or gateway nothing is
    staged (the interface only gets its metric elsewhere). Sections are
    added when missing and updated in place when their values went stale
    (e.g. the DHCP lease changed).
    """
    if not ip or not gateway:
        return False
    values = _network_values(client)
    table = str(table_id)
    desired_sections = (
        (rule_name, "rule", {"src": f"{ip}/32", "lookup": table, "priority": table}),
        (
            route_name,
            "route",
            {"interface": net_section, "target": "0.0.0.0/0", "gateway": gateway, "table": table},
        ),
    )
    changed = False
    for name, type_, desired in desired_sections:
        existing = values.get(name)
        if not isinstance(existing, dict):
            client.uci_add("network", type_, name, desired)
            changed = True
        elif any(existing.get(key) != value for key, value in desired.items()):
            client.uci_set("network", name, desired)
            changed = True
    return changed


def commit_and_reload(client: UbusClient) -> None:
    """Commit the network config and reload netifd so staged routes apply."""
    client.uci_commit("network")
    client.call("rc", "init", {"name": "network", "action": "reload"})
