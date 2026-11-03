"""Simulation configuration and status models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bpi_vif_manager.simulation.metrics import CurlTiming, PingStats


@dataclass
class SimulationResult:
    """Aggregated success/failure counters for one simulation type on one VIF."""

    attempts: int = 0
    successes: int = 0
    failures: int = 0

    @property
    def success_rate(self) -> float:
        return (self.successes / self.attempts * 100) if self.attempts > 0 else 0.0

    @property
    def display(self) -> str:
        if self.attempts == 0:
            return "\u2014"
        return f"{self.successes}/{self.attempts} ({self.success_rate:.0f}%)"


@dataclass
class SimulationConfig:
    """Configuration for traffic simulation."""

    duration_minutes: int = 10
    enable_web: bool = True
    enable_download: bool = False
    download_rate_mbps: float = 5.0
    enable_dns: bool = False
    dns_server: str = "223.5.5.5"
    enable_ping: bool = False
    ping_target: str = "192.168.31.1"
    web_interval_sec: int = 10
    download_interval_sec: int = 5
    dns_interval_sec: int = 5
    ping_interval_sec: int = 1


@dataclass
class SimulationStatus:
    """Runtime status of a single VIF during simulation."""

    vif_index: int
    iface: str
    ip: str
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_rate: float = 0.0
    tx_rate: float = 0.0
    active_types: list[str] = field(default_factory=list)
    web_result: SimulationResult = field(default_factory=SimulationResult)
    download_result: SimulationResult = field(default_factory=SimulationResult)
    dns_result: SimulationResult = field(default_factory=SimulationResult)
    ping_result: SimulationResult = field(default_factory=SimulationResult)
    web_timings: list[CurlTiming] = field(default_factory=list)
    download_timings: list[CurlTiming] = field(default_factory=list)
    ping_stats: PingStats | None = None
