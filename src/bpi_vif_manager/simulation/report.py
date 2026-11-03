"""Markdown report generator for simulation results."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bpi_vif_manager.simulation.config import SimulationConfig, SimulationStatus
    from bpi_vif_manager.simulation.metrics import ChannelSurvey, WifiStationStats


def _pct(num: int, den: int) -> str:
    if den == 0:
        return "—"
    return f"{num}/{den} ({num / den * 100:.0f}%)"


def _ms(val: float) -> str:
    if val <= 0:
        return "—"
    return f"{val:.1f}"


def _mb(val: float) -> str:
    return f"{val:.1f}"


def generate_report(
    config: SimulationConfig,
    statuses: list[SimulationStatus],
    wifi_before: dict[int, WifiStationStats],
    wifi_after: dict[int, WifiStationStats],
    survey_before: dict[int, ChannelSurvey],
    survey_after: dict[int, ChannelSurvey],
    started_at: datetime,
    finished_at: datetime,
) -> str:
    """Generate a full simulation test report as markdown."""
    lines: list[str] = []
    _a = lines.append

    duration = (finished_at - started_at).total_seconds()

    _a("# Simulation Test Report\n")
    _a(f"**Generated:** {finished_at.strftime('%Y-%m-%d %H:%M:%S')}\n")
    _a(f"**Duration:** {duration:.0f}s (configured: {config.duration_minutes} min)\n")
    _a(f"**VIFs tested:** {len(statuses)}\n")

    # ── 1. Configuration ──
    _a("## 1. Configuration\n")
    _a("| Parameter | Value |")
    _a("|-----------|-------|")
    _a(f"| Duration | {config.duration_minutes} min |")
    if config.enable_web:
        _a(f"| Web Browsing | enabled (interval: {config.web_interval_sec}s) |")
    if config.enable_download:
        _a(
            f"| File Download | enabled ({config.download_rate_mbps} Mbps, "
            f"interval: {config.download_interval_sec}s) |"
        )
    if config.enable_dns:
        _a(
            f"| DNS Query | enabled (server: {config.dns_server}, "
            f"interval: {config.dns_interval_sec}s) |"
        )
    if config.enable_ping:
        _a(
            f"| Ping | enabled (target: {config.ping_target}, "
            f"interval: {config.ping_interval_sec}s) |"
        )
    _a("")

    # ── 2. Summary ──
    _a("## 2. Summary\n")
    _a("| VIF | Interface | IP | Web | Download | DNS | Ping | Total |")
    _a("|-----|-----------|-----|-----|----------|-----|------|-------|")
    for s in statuses:
        total_a = (
            s.web_result.attempts
            + s.download_result.attempts
            + s.dns_result.attempts
            + s.ping_result.attempts
        )
        total_s = (
            s.web_result.successes
            + s.download_result.successes
            + s.dns_result.successes
            + s.ping_result.successes
        )
        _a(
            f"| {s.vif_index} | {s.iface} | {s.ip} | "
            f"{s.web_result.display} | {s.download_result.display} | "
            f"{s.dns_result.display} | {s.ping_result.display} | "
            f"{_pct(total_s, total_a)} |"
        )
    _a("")

    # Aggregate
    _a("### Aggregate\n")
    _a("| Type | Attempts | Successes | Failures | Rate |")
    _a("|------|----------|-----------|----------|------|")
    agg = [
        ("Web", [s.web_result for s in statuses]),
        ("Download", [s.download_result for s in statuses]),
        ("DNS", [s.dns_result for s in statuses]),
        ("Ping", [s.ping_result for s in statuses]),
    ]
    grand_a = grand_s = 0
    for label, results in agg:
        a = sum(r.attempts for r in results)
        s = sum(r.successes for r in results)
        f = a - s
        grand_a += a
        grand_s += s
        rate = f"{s / a * 100:.1f}%" if a > 0 else "—"
        _a(f"| {label} | {a} | {s} | {f} | {rate} |")
    grand_f = grand_a - grand_s
    grand_rate = f"{grand_s / grand_a * 100:.1f}%" if grand_a > 0 else "—"
    _a(f"| **Total** | **{grand_a}** | **{grand_s}** | **{grand_f}** | **{grand_rate}** |")
    _a("")

    # ── 3. Application Layer ──
    _a("## 3. Application Layer (curl timing)\n")
    has_timing = any(s.web_timings or s.download_timings for s in statuses)
    if has_timing:
        _a(
            "| VIF | Type | Count | Avg DNS (ms) | Avg TCP (ms) "
            "| Avg TTFB (ms) | Avg Total (ms) | Avg Speed |"
        )
        _a(
            "|-----|------|-------|-------------|-------------|--------------|----------------|-----------|"
        )
        for s in statuses:
            for label, timings in [("Web", s.web_timings), ("Download", s.download_timings)]:
                if not timings:
                    continue
                n = len(timings)
                avg_dns = sum(t.dns_ms for t in timings) / n
                avg_tcp = sum(t.tcp_ms for t in timings) / n
                avg_ttfb = sum(t.ttfb_ms for t in timings) / n
                avg_total = sum(t.total_ms for t in timings) / n
                avg_speed = sum(t.speed_bps for t in timings) / n
                speed_str = f"{avg_speed / 1_000_000:.1f} MB/s" if avg_speed > 0 else "—"
                _a(
                    f"| {s.vif_index} | {label} | {n} | "
                    f"{_ms(avg_dns)} | {_ms(avg_tcp)} | {_ms(avg_ttfb)} | "
                    f"{_ms(avg_total)} | {speed_str} |"
                )
        _a("")
    else:
        _a("*No detailed timing data collected.*\n")

    # ── 4. Network Layer ──
    _a("## 4. Network Layer (ping)\n")
    has_ping = any(s.ping_stats for s in statuses)
    if has_ping:
        _a("| VIF | Loss (%) | RTT Min (ms) | RTT Avg (ms) | RTT Max (ms) | Jitter (ms) |")
        _a("|-----|----------|-------------|-------------|-------------|------------|")
        for s in statuses:
            if s.ping_stats:
                p = s.ping_stats
                _a(
                    f"| {s.vif_index} | {p.pkt_loss_pct:.0f} | "
                    f"{_ms(p.rtt_min_ms)} | {_ms(p.rtt_avg_ms)} | "
                    f"{_ms(p.rtt_max_ms)} | {_ms(p.rtt_mdev_ms)} |"
                )
        _a("")
    else:
        _a("*No ping data collected.*\n")

    # ── 5. WiFi Driver Layer ──
    _a("## 5. WiFi Driver Layer\n")
    if wifi_after:
        _a("### Signal & Rate (end of simulation)\n")
        _a(
            "| VIF | Signal (dBm) | Signal Avg | TX Rate (Mbps) "
            "| RX Rate (Mbps) | ACK Signal | Expected TP |"
        )
        _a(
            "|-----|-------------|-----------|---------------|---------------|-----------|------------|"
        )
        for idx, w in sorted(wifi_after.items()):
            chains = ",".join(f"{c:.0f}" for c in w.signal_per_chain) if w.signal_per_chain else "—"
            _a(
                f"| {idx} | {w.signal_dbm:.0f} [{chains}] | {w.signal_avg_dbm:.0f} | "
                f"{w.tx_bitrate_mbps:.1f} | {w.rx_bitrate_mbps:.1f} | "
                f"{w.ack_signal_dbm:.0f} | {w.expected_throughput_mbps:.0f} |"
            )
        _a("")

        _a("### Retries & Failures (delta)\n")
        _a("| VIF | TX Retries Δ | TX Failed Δ | Beacon Loss Δ |")
        _a("|-----|-------------|------------|--------------|")
        for idx in sorted(wifi_after.keys()):
            after = wifi_after[idx]
            before = wifi_before.get(idx)
            if before:
                dr = after.tx_retries - before.tx_retries
                df = after.tx_failed - before.tx_failed
                db = after.beacon_loss - before.beacon_loss
            else:
                dr = after.tx_retries
                df = after.tx_failed
                db = after.beacon_loss
            _a(f"| {idx} | {dr} | {df} | {db} |")
        _a("")

    # ── 6. WiFi PHY Layer ──
    _a("## 6. WiFi PHY Layer\n")
    if survey_after:
        _a("### Channel Utilization (delta during simulation)\n")
        _a(
            "| VIF | Freq (MHz) | Noise (dBm) | Busy Δ (ms) "
            "| Active Δ (ms) | Busy % | RX Δ (ms) | TX Δ (ms) |"
        )
        _a(
            "|-----|-----------|------------|------------|--------------|-------|----------|----------|"
        )
        for idx in sorted(survey_after.keys()):
            after = survey_after[idx]
            before = survey_before.get(idx)
            if before:
                d_busy = after.busy_ms - before.busy_ms
                d_active = after.active_ms - before.active_ms
                d_rx = after.rx_ms - before.rx_ms
                d_tx = after.tx_ms - before.tx_ms
            else:
                d_busy = after.busy_ms
                d_active = after.active_ms
                d_rx = after.rx_ms
                d_tx = after.tx_ms
            busy_pct = f"{d_busy / d_active * 100:.1f}" if d_active > 0 else "—"
            _a(
                f"| {idx} | {after.frequency_mhz} | {after.noise_dbm:.0f} | "
                f"{d_busy} | {d_active} | {busy_pct} | {d_rx} | {d_tx} |"
            )
        _a("")

    # ── 7. Traffic Statistics ──
    _a("## 7. Traffic Statistics\n")
    _a("| VIF | Interface | RX (MB) | TX (MB) |")
    _a("|-----|-----------|---------|---------|")
    for s in statuses:
        rx_mb = s.rx_bytes / 1_000_000
        tx_mb = s.tx_bytes / 1_000_000
        _a(f"| {s.vif_index} | {s.iface} | {rx_mb:.1f} | {tx_mb:.1f} |")
    _a("")

    return "\n".join(lines)
