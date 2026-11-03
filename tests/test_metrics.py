"""Tests for simulation metrics parsing."""

from bpi_vif_manager.simulation.metrics import (
    ChannelSurvey,
    CurlTiming,
    PingStats,
    WifiStationStats,
)


def test_curl_timing_defaults():
    t = CurlTiming()
    assert t.dns_ms == 0.0
    assert t.http_code == 0
    assert t.total_ms == 0.0


def test_ping_stats_defaults():
    p = PingStats()
    assert p.pkt_loss_pct == 100.0
    assert p.packets_sent == 0
    assert p.rtt_avg_ms == 0.0


def test_ping_stats_loss_calc():
    p = PingStats(packets_sent=10, packets_recv=8, pkt_loss_pct=20.0)
    assert p.pkt_loss_pct == 20.0
    assert p.packets_recv == 8


def test_wifi_station_defaults():
    w = WifiStationStats()
    assert w.signal_dbm == 0.0
    assert w.tx_retries == 0
    assert w.signal_per_chain == []


def test_channel_survey_defaults():
    c = ChannelSurvey()
    assert c.frequency_mhz == 0
    assert c.busy_pct == 0.0


def test_channel_survey_busy_pct():
    c = ChannelSurvey(active_ms=1000, busy_ms=87)
    c.busy_pct = c.busy_ms / c.active_ms * 100
    assert abs(c.busy_pct - 8.7) < 0.01
