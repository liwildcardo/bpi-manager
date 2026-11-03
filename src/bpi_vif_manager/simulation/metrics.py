"""Low-level metrics collection from BPi via SSH."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bpi_vif_manager.simulation._ssh import ssh_exec


@dataclass
class CurlTiming:
    """Timing breakdown from a single curl request."""

    dns_ms: float = 0.0
    tcp_ms: float = 0.0
    ttfb_ms: float = 0.0
    total_ms: float = 0.0
    speed_bps: float = 0.0
    http_code: int = 0
    size_bytes: int = 0


@dataclass
class PingStats:
    """Aggregated ping statistics from a batch of pings."""

    rtt_min_ms: float = 0.0
    rtt_avg_ms: float = 0.0
    rtt_max_ms: float = 0.0
    rtt_mdev_ms: float = 0.0
    pkt_loss_pct: float = 100.0
    packets_sent: int = 0
    packets_recv: int = 0


@dataclass
class WifiStationStats:
    """Per-station WiFi driver metrics from iw station dump."""

    signal_dbm: float = 0.0
    signal_per_chain: list[float] = field(default_factory=list)
    signal_avg_dbm: float = 0.0
    tx_bitrate_mbps: float = 0.0
    rx_bitrate_mbps: float = 0.0
    tx_retries: int = 0
    tx_failed: int = 0
    beacon_loss: int = 0
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_packets: int = 0
    tx_packets: int = 0
    ack_signal_dbm: float = 0.0
    expected_throughput_mbps: float = 0.0


@dataclass
class ChannelSurvey:
    """Channel survey metrics from iw survey dump."""

    frequency_mhz: int = 0
    noise_dbm: float = 0.0
    active_ms: int = 0
    busy_ms: int = 0
    rx_ms: int = 0
    tx_ms: int = 0
    busy_pct: float = 0.0


# ---------------------------------------------------------------------------
# curl timing
# ---------------------------------------------------------------------------

_CURL_FMT = (
    "%{time_namelookup} %{time_connect} %{time_starttransfer} "
    "%{time_total} %{speed_download} %{http_code} %{size_download}"
)


def collect_curl_timing(host: str, username: str, iface: str, url: str) -> CurlTiming:
    """Run a single curl request and parse timing breakdown."""
    cmd = f"curl -s -L --interface {iface} -o /dev/null -w '{_CURL_FMT}' -m 15 {url}"
    try:
        result = ssh_exec(host, username, cmd, timeout=20)
        parts = result.stdout.strip().split()
        if len(parts) >= 7:
            return CurlTiming(
                dns_ms=float(parts[0]) * 1000,
                tcp_ms=float(parts[1]) * 1000,
                ttfb_ms=float(parts[2]) * 1000,
                total_ms=float(parts[3]) * 1000,
                speed_bps=float(parts[4]),
                http_code=int(parts[5]),
                size_bytes=int(parts[6]),
            )
    except Exception:
        pass
    return CurlTiming()


# ---------------------------------------------------------------------------
# ping batch
# ---------------------------------------------------------------------------

_PING_STATS_RE = re.compile(
    r"(?:rtt|round-trip)\s+min/avg/max(?:/mdev)?\s*=\s*"
    r"([\d.]+)/([\d.]+)/([\d.]+)(?:/([\d.]+))?\s*ms"
)
_PING_LOSS_RE = re.compile(r"(\d+)% packet loss")


def collect_ping_stats(
    host: str, username: str, source_ip: str, target: str, count: int = 10
) -> PingStats:
    """Run a batch of pings and parse RTT/jitter/loss."""
    cmd = f"ping -I {source_ip} -c {count} -W 3 {target}"
    try:
        result = ssh_exec(host, username, cmd, timeout=count * 2 + 10)
        out = result.stdout
        stats = PingStats(packets_sent=count)

        loss_m = _PING_LOSS_RE.search(out)
        if loss_m:
            stats.pkt_loss_pct = float(loss_m.group(1))

        rtt_m = _PING_STATS_RE.search(out)
        if rtt_m:
            stats.rtt_min_ms = float(rtt_m.group(1))
            stats.rtt_avg_ms = float(rtt_m.group(2))
            stats.rtt_max_ms = float(rtt_m.group(3))
            if rtt_m.group(4):
                stats.rtt_mdev_ms = float(rtt_m.group(4))
            stats.packets_recv = int(count * (100 - stats.pkt_loss_pct) / 100)

        return stats
    except Exception:
        return PingStats(packets_sent=count, pkt_loss_pct=100.0)


# ---------------------------------------------------------------------------
# WiFi driver: iw station dump
# ---------------------------------------------------------------------------

_SIGNAL_RE = re.compile(r"signal:\s+(-?\d+)\s+\[(-?\d+),\s*(-?\d+),\s*(-?\d+)\]")
_SIGNAL_AVG_RE = re.compile(r"signal avg:\s+(-?\d+)")
_TX_RATE_RE = re.compile(r"tx bitrate:\s+([\d.]+)\s+MBit/s")
_RX_RATE_RE = re.compile(r"rx bitrate:\s+([\d.]+)\s+MBit/s")
_RETRIES_RE = re.compile(r"tx retries:\s+(\d+)")
_FAILED_RE = re.compile(r"tx failed:\s+(\d+)")
_BEACON_LOSS_RE = re.compile(r"beacon loss:\s+(\d+)")
_RX_BYTES_RE = re.compile(r"rx bytes:\s+(\d+)")
_TX_BYTES_RE = re.compile(r"tx bytes:\s+(\d+)")
_RX_PKTS_RE = re.compile(r"rx packets:\s+(\d+)")
_TX_PKTS_RE = re.compile(r"tx packets:\s+(\d+)")
_ACK_RE = re.compile(r"avg ack signal:\s+(-?\d+)")
_EXPECTED_RE = re.compile(r"expected throughput:\s+([\d.]+)Mbps")


def collect_wifi_station(host: str, username: str, iface: str) -> WifiStationStats:
    """Parse iw station dump for the given interface."""
    try:
        result = ssh_exec(host, username, f"iw dev {iface} station dump", timeout=10)
        out = result.stdout
        stats = WifiStationStats()

        m = _SIGNAL_RE.search(out)
        if m:
            stats.signal_dbm = float(m.group(1))
            stats.signal_per_chain = [float(m.group(i)) for i in (2, 3, 4)]

        m = _SIGNAL_AVG_RE.search(out)
        if m:
            stats.signal_avg_dbm = float(m.group(1))

        m = _TX_RATE_RE.search(out)
        if m:
            stats.tx_bitrate_mbps = float(m.group(1))

        m = _RX_RATE_RE.search(out)
        if m:
            stats.rx_bitrate_mbps = float(m.group(1))

        m = _RETRIES_RE.search(out)
        if m:
            stats.tx_retries = int(m.group(1))

        m = _FAILED_RE.search(out)
        if m:
            stats.tx_failed = int(m.group(1))

        m = _BEACON_LOSS_RE.search(out)
        if m:
            stats.beacon_loss = int(m.group(1))

        m = _RX_BYTES_RE.search(out)
        if m:
            stats.rx_bytes = int(m.group(1))

        m = _TX_BYTES_RE.search(out)
        if m:
            stats.tx_bytes = int(m.group(1))

        m = _RX_PKTS_RE.search(out)
        if m:
            stats.rx_packets = int(m.group(1))

        m = _TX_PKTS_RE.search(out)
        if m:
            stats.tx_packets = int(m.group(1))

        m = _ACK_RE.search(out)
        if m:
            stats.ack_signal_dbm = float(m.group(1))

        m = _EXPECTED_RE.search(out)
        if m:
            stats.expected_throughput_mbps = float(m.group(1))

        return stats
    except Exception:
        return WifiStationStats()


# ---------------------------------------------------------------------------
# WiFi PHY: iw survey dump
# ---------------------------------------------------------------------------

_FREQ_RE = re.compile(r"frequency:\s+(\d+)\s+MHz\s*(\[in use\])?")
_NOISE_RE = re.compile(r"noise:\s+(-?\d+)\s+dBm")
_ACTIVE_RE = re.compile(r"channel active time:\s+(\d+)\s+ms")
_BUSY_RE = re.compile(r"channel busy time:\s+(\d+)\s+ms")
_RX_TIME_RE = re.compile(r"channel receive time:\s+(\d+)\s+ms")
_TX_TIME_RE = re.compile(r"channel transmit time:\s+(\d+)\s+ms")


def collect_channel_survey(host: str, username: str, iface: str) -> ChannelSurvey:
    """Parse iw survey dump for the in-use channel."""
    try:
        result = ssh_exec(host, username, f"iw dev {iface} survey dump", timeout=10)
        out = result.stdout

        # Split into per-frequency blocks and find [in use]
        blocks = re.split(r"(?=Survey data)", out)
        active_block = ""
        for block in blocks:
            if "[in use]" in block:
                active_block = block
                break
        if not active_block and blocks:
            active_block = blocks[-1]

        survey = ChannelSurvey()

        m = _FREQ_RE.search(active_block)
        if m:
            survey.frequency_mhz = int(m.group(1))

        m = _NOISE_RE.search(active_block)
        if m:
            survey.noise_dbm = float(m.group(1))

        m = _ACTIVE_RE.search(active_block)
        if m:
            survey.active_ms = int(m.group(1))

        m = _BUSY_RE.search(active_block)
        if m:
            survey.busy_ms = int(m.group(1))

        m = _RX_TIME_RE.search(active_block)
        if m:
            survey.rx_ms = int(m.group(1))

        m = _TX_TIME_RE.search(active_block)
        if m:
            survey.tx_ms = int(m.group(1))

        if survey.active_ms > 0:
            survey.busy_pct = survey.busy_ms / survey.active_ms * 100

        return survey
    except Exception:
        return ChannelSurvey()
