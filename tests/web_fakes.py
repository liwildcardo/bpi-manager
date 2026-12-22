"""Shared fakes for webapp tests (Qt-free)."""

from __future__ import annotations

from dataclasses import dataclass, field

from bpi_vif_manager.models import ApInfo, RadioInfo, VifStatus, WiredClientStatus
from bpi_vif_manager.webapp.report_model import ClientIdentity, ConfiguredInventory


@dataclass
class FakeUbusClient:
    host: str = "192.168.1.1"
    port: int = 80
    logged_in: bool = True

    def login(self, username: str, password: str) -> bool:
        return self.logged_in


class FakeWirelessManager:
    """Just enough WirelessManager surface for DeviceSession + ops tests."""

    def __init__(self, client=None, username: str = "root") -> None:
        self.client = client or FakeUbusClient()
        self.created: list = []
        self.deleted: list = []
        self.cleanup_calls = 0
        self.renewed: list[str] = []
        self.restarted: list[str] = []
        self.fan_mode = None
        self.iface_statuses: dict[str, dict] = {}
        self.associated: dict[int, bool] = {}
        self.residuals: dict[str, list[int]] = {}
        self.scan_aps: list[ApInfo] = []
        self.max_stas = 19
        self.lan_ip = "192.168.1.1"
        self.policy_route_calls = 0
        self.policy_route_error: Exception | None = None
        self._policy_bindings = None
        self.configured_clients: dict[int, ClientIdentity] = {}

    def ensure_policy_routes(self, *, bindings=None, force_commit=False) -> bool:
        self.policy_route_calls += 1
        if self.policy_route_error is not None:
            raise self.policy_route_error
        if bindings is None:
            bindings = self.get_vif_bindings()
        changed = bindings != self._policy_bindings
        self._policy_bindings = {index: dict(binding) for index, binding in bindings.items()}
        return changed or force_commit

    # --- connect flow ---
    def get_radios(self) -> list[RadioInfo]:
        return [
            RadioInfo("radio0", "2g", 6, "HE20", "platform/soc/18000000.wifi"),
            RadioInfo("radio1", "5g", 36, "HE80", "platform/soc/18000000.wifi"),
        ]

    def get_max_stas(self) -> int:
        return self.max_stas

    def has_fan_hardware(self) -> bool:
        return False

    def set_fan_mode(self, mode: str) -> bool:
        self.fan_mode = mode
        return True

    def discover_existing_vifs(self) -> dict[str, list[int]]:
        return {k: list(v) for k, v in self.residuals.items()}

    # --- scan ---
    def scan(self, radio_name: str) -> list[ApInfo]:
        return list(self.scan_aps)

    # --- VIF ops ---
    def create_vif(self, cfg) -> None:
        self.created.append(cfg)
        self.configured_clients[cfg.index] = ClientIdentity(
            cfg.index,
            cfg.macaddr,
            radio=cfg.radio_name,
            ssid=cfg.ssid,
            bssid=cfg.bssid,
        )
        indices = self.residuals.setdefault(cfg.radio_name, [])
        if cfg.index not in indices:
            indices.append(cfg.index)

    def delete_vifs(self, indices) -> None:
        self.deleted.append(list(indices))
        for index in indices:
            self.configured_clients.pop(index, None)
            for radio, radio_indices in list(self.residuals.items()):
                if index in radio_indices:
                    radio_indices.remove(index)
                if not radio_indices:
                    del self.residuals[radio]

    def cleanup_all_vifs(self) -> None:
        self.cleanup_calls += 1
        self.configured_clients.clear()
        self.residuals.clear()

    def get_configured_clients(self) -> ConfiguredInventory:
        identities = dict(self.configured_clients)
        for radio, indices in self.residuals.items():
            for index in indices:
                identities.setdefault(
                    index,
                    ClientIdentity(index, "02:00:00:00:00:01", radio=radio, ssid="test"),
                )
        return ConfiguredInventory(list(identities.values()), True)

    def get_vif_network_name(self, index: int) -> str:
        return f"vif{index}_net"

    def get_interface_statuses(self) -> dict[str, dict]:
        out = dict(self.iface_statuses)
        out.setdefault("lan", {"up": True, "ip": self.lan_ip})
        return out

    def get_associated_states(self, indices) -> dict[int, bool]:
        return {i: self.associated.get(i, False) for i in indices}

    def get_vif_bindings(self) -> dict[int, dict[str, str]]:
        return {}

    def get_vif_status(self, index: int) -> VifStatus | None:
        return VifStatus(
            index=index,
            radio_name="radio0",
            ssid="test",
            bssid="aa:bb:cc:dd:ee:ff",
            ip_address="",
            state="",
            macaddr="02:00:00:00:00:01",
        )

    def renew_dhcp(self, net_name: str) -> bool:
        self.renewed.append(net_name)
        return True

    def restart_interface(self, net_name: str) -> bool:
        self.restarted.append(net_name)
        return True

    def set_lan_ip(self, ip: str) -> None:
        self.lan_ip = ip

    # --- system ---
    def get_system_info(self) -> dict:
        return {
            "board": {"model": "BPI-R3-Mini", "kernel": "6.6", "release": {}},
            "info": {"uptime": 600, "load": [10, 20, 30]},
        }

    def get_temperatures(self) -> dict:
        return {"cpu": 45.0, "wifi_2g": 40.0, "wifi_5g": 42.0}

    def get_fan_status(self) -> dict:
        return {"enable": 1, "pwm": 255}


class FakeWiredManager:
    def __init__(self, client=None) -> None:
        self.client = client
        self.created: list = []
        self.deleted: list = []
        self.apply_calls = 0
        self.cleanup_calls = 0
        self.suppress_calls = 0
        self.restore_calls = 0
        self.residuals: dict[int, dict] = {}
        self.statuses: list[WiredClientStatus] = []
        self.fail_probe = False
        self.policy_route_calls = 0
        self.policy_route_error: Exception | None = None
        self.configured_clients: dict[int, ClientIdentity] = {}

    def ensure_policy_routes(self) -> bool:
        self.policy_route_calls += 1
        if self.policy_route_error is not None:
            raise self.policy_route_error
        return False

    def ensure_wan_suppressed(self) -> None:
        self.suppress_calls += 1

    def discover_existing(self) -> dict[int, dict]:
        if self.fail_probe:
            raise RuntimeError("unreachable")
        return {k: dict(v) for k, v in self.residuals.items()}

    def get_client_statuses(self) -> list[WiredClientStatus]:
        if self.fail_probe:
            raise RuntimeError("unreachable")
        return list(self.statuses)

    def create_client(self, index: int, vlan_id, macaddr: str) -> None:
        self.created.append((index, vlan_id, macaddr))
        self.configured_clients[index] = ClientIdentity(index, macaddr, vlan_id=vlan_id)

    def delete_client(self, index: int) -> None:
        self.deleted.append(index)
        self.created = [entry for entry in self.created if entry[0] != index]
        self.configured_clients.pop(index, None)
        self.residuals.pop(index, None)
        self.statuses = [status for status in self.statuses if status.index != index]

    def apply(self) -> None:
        self.apply_calls += 1

    def restore_wan_if_ours(self) -> bool:
        self.restore_calls += 1
        return True

    def has_wan_marker(self) -> bool:
        return False

    def cleanup_all(self) -> None:
        self.cleanup_calls += 1
        self.configured_clients.clear()
        self.residuals.clear()
        self.statuses.clear()

    def get_configured_clients(self) -> ConfiguredInventory:
        identities = dict(self.configured_clients)
        for index, _vlan_id, macaddr in self.created:
            identities.setdefault(index, ClientIdentity(index, macaddr))
        for index, info in self.residuals.items():
            identities.setdefault(
                index,
                ClientIdentity(
                    index,
                    info.get("macaddr", "02:00:00:00:00:02"),
                    vlan_id=info.get("vlan_id"),
                ),
            )
        return ConfiguredInventory(list(identities.values()), True)


@dataclass
class LogSink:
    """Collects translated log events for assertions."""

    events: list = field(default_factory=list)

    def texts(self) -> list[str]:
        return [e["text"] for e in self.events]
