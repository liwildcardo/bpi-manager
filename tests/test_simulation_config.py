from bpi_vif_manager.simulation.config import (
    SimulationConfig,
    SimulationResult,
    SimulationStatus,
)


def test_simulation_result_default():
    r = SimulationResult()
    assert r.attempts == 0
    assert r.successes == 0
    assert r.failures == 0
    assert r.success_rate == 0.0
    assert r.display == "\u2014"


def test_simulation_result_display():
    r = SimulationResult(attempts=15, successes=12, failures=3)
    assert r.success_rate == 80.0
    assert r.display == "12/15 (80%)"


def test_simulation_result_all_fail():
    r = SimulationResult(attempts=5, successes=0, failures=5)
    assert r.success_rate == 0.0
    assert r.display == "0/5 (0%)"


def test_simulation_config_defaults():
    c = SimulationConfig()
    assert c.duration_minutes == 10
    assert c.enable_web is True
    assert c.enable_download is False
    assert c.download_rate_mbps == 5.0
    assert c.enable_dns is False
    assert c.dns_server == "223.5.5.5"
    assert c.enable_ping is False
    assert c.ping_target == "192.168.31.1"
    assert c.web_interval_sec == 10
    assert c.download_interval_sec == 5
    assert c.dns_interval_sec == 5
    assert c.ping_interval_sec == 1


def test_simulation_config_custom():
    c = SimulationConfig(
        duration_minutes=30,
        enable_web=True,
        enable_download=True,
        download_rate_mbps=10.0,
        enable_dns=True,
        dns_server="119.29.29.29",
        enable_ping=True,
        ping_target="qq.com",
    )
    assert c.duration_minutes == 30
    assert c.download_rate_mbps == 10.0
    assert c.dns_server == "119.29.29.29"
    assert c.ping_target == "qq.com"


def test_simulation_status():
    status = SimulationStatus(vif_index=0, iface="phy1-sta0", ip="192.168.31.33")
    assert status.vif_index == 0
    assert status.rx_bytes == 0
    assert status.tx_bytes == 0
    assert status.rx_rate == 0.0
    assert status.active_types == []
    assert isinstance(status.web_result, SimulationResult)
    assert isinstance(status.download_result, SimulationResult)
    assert isinstance(status.dns_result, SimulationResult)
    assert isinstance(status.ping_result, SimulationResult)


def test_simulation_status_with_data():
    status = SimulationStatus(
        vif_index=1,
        iface="phy1-sta1",
        ip="192.168.31.50",
        rx_bytes=1024000,
        tx_bytes=512000,
        rx_rate=102400.0,
        tx_rate=51200.0,
        active_types=["web", "ping"],
    )
    assert status.rx_bytes == 1024000
    assert "web" in status.active_types
