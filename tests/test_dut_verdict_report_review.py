from __future__ import annotations

from bpi_vif_manager.webapp.monitor import MonitorStore
from bpi_vif_manager.webapp.monitor_report import write_monitor_report
from bpi_vif_manager.webapp.report_model import BusinessAttempt
from tests.test_dut_verdict_report import MAC, _mount, _request, _samples


def _download_result(tmp_path, *, rx_bytes_delta, observed_at=80.0, finished_at=90.0):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=50.0, ended=81.0)
        _samples(store, mount_id, start=50.0)
        store.write_business_attempts(
            [
                BusinessAttempt(
                    attempt_id="download-1",
                    run_id="run-1",
                    device_id="A",
                    client_type="wireless",
                    index=0,
                    mac=MAC,
                    mount_id=mount_id,
                    target_host="example.com",
                    queued_at=60.0,
                    started_at=60.0,
                    finished_at=finished_at,
                    observed_at=observed_at,
                    status="success",
                    exit_code=0,
                    rx_bytes_delta=rx_bytes_delta,
                )
            ]
        )
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        return result, open(result.path, encoding="utf-8").read()
    finally:
        store.close()


def test_download_missing_zero_and_late_observation_have_distinct_verdicts(tmp_path):
    missing_result, missing_text = _download_result(tmp_path / "missing", rx_bytes_delta=None)
    assert missing_result.verdict == "inconclusive"
    assert "缺少退出码或已观测 RX 增量" in missing_text

    zero_result, zero_text = _download_result(tmp_path / "zero", rx_bytes_delta=0)
    assert zero_result.verdict == "fail"
    assert "实测 RX 增量不大于 0" in zero_text

    late_result, late_text = _download_result(
        tmp_path / "late", rx_bytes_delta=123, observed_at=120.0
    )
    assert late_result.verdict == "inconclusive"
    assert "截止后才观测到结果" in late_text
    confirmed_late_result, confirmed_late_text = _download_result(
        tmp_path / "confirmed-late",
        rx_bytes_delta=123,
        observed_at=120.0,
        finished_at=120.0,
    )
    assert confirmed_late_result.verdict == "inconclusive"
    assert "截止后确认" in confirmed_late_text


def test_unknown_state_before_disconnect_is_not_lost(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=500.0)
        rows = []
        for timestamp in range(0, 470, 5):
            rows.append(
                {
                    "ts": float(timestamp),
                    "device_id": "A",
                    "device_host": "192.0.2.10",
                    "device_name": "设备A",
                    "client_type": "wireless",
                    "index": 0,
                    "iface": "phy1-sta0",
                    "mac": MAC,
                    "state": "online",
                    "ip": "198.51.100.2",
                    "ping_dut_loss": 0.0,
                    "ping_dut_rtt": 10.0,
                    "ping_wan_loss": 0.0,
                    "ping_wan_rtt": 20.0,
                    "dns_ok": True,
                    "dns_ms": 10.0,
                    "http_code": 200,
                    "http_ms": 20.0,
                    "rx_bytes": 100 + timestamp,
                    "tx_bytes": 100 + timestamp,
                    "report_mount_id": mount_id,
                    "report_observed_at": float(timestamp),
                }
            )
        rows.append(dict(rows[-1], ts=485.0, report_observed_at=485.0))
        for timestamp in (470.0, 475.0, 480.0, 490.0):
            rows.append(
                {
                    **rows[0],
                    "ts": timestamp,
                    "report_observed_at": timestamp,
                    "state": "unknown",
                    "ip": "",
                }
            )
        rows.append(
            {
                **rows[0],
                "ts": 495.0,
                "report_observed_at": 495.0,
                "state": "disconnect",
                "ip": "",
            }
        )
        store.insert(rows)
        result = write_monitor_report(
            store,
            _request(start=0.0, end=500.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.verdict == "fail"
        assert "断开次数: 1" in text
    finally:
        store.close()
