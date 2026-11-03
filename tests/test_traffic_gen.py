"""Tests for traffic_gen module."""

from bpi_vif_manager.simulation.traffic_gen import (
    DNS_DOMAINS,
    DOWNLOAD_URLS,
    PING_TARGETS,
    WEB_URLS,
    TrafficGenerator,
)

# ---------------------------------------------------------------------------
# Step 1: URL/target list tests
# ---------------------------------------------------------------------------


def test_web_urls_not_empty():
    assert len(WEB_URLS) >= 5
    for url in WEB_URLS:
        assert url.startswith("http://")


def test_download_urls_not_empty():
    assert len(DOWNLOAD_URLS) >= 3
    for url in DOWNLOAD_URLS:
        assert url.startswith("http://")


def test_dns_domains_not_empty():
    assert len(DNS_DOMAINS) >= 4


def test_ping_targets_not_empty():
    assert len(PING_TARGETS) >= 1


# ---------------------------------------------------------------------------
# Step 5: Command builder tests
# ---------------------------------------------------------------------------


def test_build_web_cmd():
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_web_cmd("phy1-sta0", "http://www.baidu.com")
    assert "--interface phy1-sta0" in cmd
    assert "-L" in cmd
    assert "http://www.baidu.com" in cmd
    assert "-o /dev/null" in cmd


def test_build_download_cmd():
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_download_cmd("phy1-sta0", "http://mirrors.tencent.com/ubuntu/ls-lR.gz", 5.0)
    assert "--interface phy1-sta0" in cmd
    assert "--limit-rate 5M" in cmd
    assert "-L" in cmd


def test_build_dns_cmd():
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_dns_cmd("baidu.com", "223.5.5.5")
    assert "nslookup" in cmd
    assert "baidu.com" in cmd
    assert "223.5.5.5" in cmd


def test_build_ping_cmd():
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_ping_cmd("192.168.31.235", "223.5.5.5")
    assert "ping" in cmd
    assert "-I 192.168.31.235" in cmd
    assert "-c 1" in cmd
    assert "223.5.5.5" in cmd


# ---------------------------------------------------------------------------
# Existing tests (retained / updated for new API)
# ---------------------------------------------------------------------------


def test_stop_all_traffic_uses_pkill():
    """Ensure stop uses pkill with prefix, not killall."""
    gen = TrafficGenerator("192.168.1.1")
    import inspect

    source = inspect.getsource(gen.stop_all_traffic)
    assert "killall" not in source
    assert "pkill" in source
    assert "bpi_sim_" in source


def test_no_running_pids_field():
    """Ensure _running_pids dead code was removed."""
    gen = TrafficGenerator("192.168.1.1")
    assert not hasattr(gen, "_running_pids")
