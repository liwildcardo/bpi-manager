"""Data models for BPi VIF Manager."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RadioInfo:
    """Information about a wireless radio (phy)."""

    name: str  # e.g. "phy0"
    band: str  # "2g" or "5g"
    channel: int
    htmode: str  # e.g. "HE20", "HE80"
    device_path: str  # e.g. "platform/soc/18000000.wifi"

    @property
    def display_name(self) -> str:
        band_label = "2.4G" if self.band == "2g" else "5G"
        return f"{self.name} ({band_label} ch{self.channel})"


@dataclass
class ApInfo:
    """Information about a scanned access point."""

    ssid: str
    bssid: str
    channel: int
    signal: int  # dBm, e.g. -45
    encryption: str  # display label, e.g. "WPA2-PSK", "open"
    frequency: int  # MHz
    uci_encryption: str = ""  # UCI value, e.g. "psk2", "sae", "none"


@dataclass
class VifConfig:
    """Configuration for a virtual interface."""

    index: int
    radio_name: str  # "radio0" or "radio1"
    ssid: str
    bssid: str
    encryption: str  # "sae-mixed", "psk2", "none", etc.
    key: str
    macaddr: str
    compat_frequency: int | None = None

    @property
    def section_name(self) -> str:
        return f"vif_{self.index}"

    @property
    def network_name(self) -> str:
        return f"vif{self.index}_net"

    @property
    def firewall_zone_name(self) -> str:
        return f"vif{self.index}_zone"


@dataclass
class VifStatus:
    """Runtime status of a virtual interface."""

    index: int
    radio_name: str
    ssid: str
    bssid: str
    ip_address: str
    state: str  # "associated", "disconnected", "scanning", etc.
    macaddr: str
    band: str = ""  # "2g", "5g", "6g"

    @property
    def is_connected(self) -> bool:
        return self.state == "associated" and bool(self.ip_address)


@dataclass
class WiredClientStatus:
    """Runtime status of a virtual wired client."""

    index: int
    macaddr: str
    vlan_id: int | None
    ip_address: str = ""
    state: str = "disconnect"  # online | offline | disconnect
    # Negotiated Ethernet link speed in Mbps, from `network.device status`
    # (netifd reports e.g. "1000F" full duplex). None when unknown / link down.
    # Wired clients have no iw station dump, so this is their 协商速率.
    link_speed: int | None = None
