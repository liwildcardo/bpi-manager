from __future__ import annotations

import sqlite3

from bpi_vif_manager.webapp.monitor import MonitorStore
from bpi_vif_manager.webapp.monitor_report import write_monitor_report
from bpi_vif_manager.webapp.probes import ProbeTargets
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


def test_report_summaries_include_insufficient_loss_and_count_units(tmp_path):
    insufficient_store = MonitorStore(tmp_path / "insufficient.sqlite")
    try:
        mount_id = _mount(insufficient_store, started=50.0, ended=81.0)
        _samples(insufficient_store, mount_id, start=50.0, count=1)
        result = write_monitor_report(
            insufficient_store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "insufficient-reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "- 关联/DHCP | 待确认" in text
        assert "- DUT | 待确认" in text
        assert "- WAN | 待确认" in text
        assert "- DNS | 待确认" in text
        assert "实际 1 个，要求至少 5 个" in text
        assert "500.0%" not in text
    finally:
        insufficient_store.close()

    loss_store = MonitorStore(tmp_path / "loss.sqlite")
    try:
        mount_id = _mount(loss_store, started=50.0, ended=81.0)
        _samples(loss_store, mount_id, start=50.0)
        conn = sqlite3.connect(loss_store.path)
        try:
            conn.execute(
                "UPDATE samples SET ping_dut_loss = 0.1 WHERE report_mount_id = ?", (mount_id,)
            )
            conn.commit()
        finally:
            conn.close()
        result = write_monitor_report(
            loss_store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "loss-reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "- DUT | 失败" in text
        assert "实际 10.0%，阈值 5.0%" in text
    finally:
        loss_store.close()


def test_on_time_observation_with_late_confirmation_has_distinct_explanation(tmp_path):
    result, text = _download_result(
        tmp_path / "late-confirmation",
        rx_bytes_delta=123,
        observed_at=80.0,
        finished_at=120.0,
    )
    assert result.verdict == "inconclusive"
    assert "截止后确认" in text


def test_excluded_mount_preserves_historical_failure_metrics(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        old = _mount(store, started=50.0, ended=81.0)
        _samples(store, old, start=50.0, bad=True)
        latest = _mount(store, started=100.0, ended=131.0)
        _samples(store, latest, start=100.0)
        result = write_monitor_report(
            store,
            _request(start=0.0, end=200.0, range_mode="lifetime"),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.verdict == "pass"
        assert old in text and "不参与判定" in text
        assert "未关联 7" in text
        assert "DUT 成功 0 / 有效 7" in text
        assert "平均丢包率 100%" in text
    finally:
        store.close()


def test_unknown_mount_sources_are_markdown_escaped(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=50.0, ended=81.0)
        _samples(store, mount_id, start=50.0)
        conn = sqlite3.connect(store.path)
        try:
            conn.execute(
                "UPDATE client_mounts SET end_source = ? WHERE mount_id = ?",
                ("[provenance](https://evil.example) **bold**", mount_id),
            )
            conn.commit()
        finally:
            conn.close()
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "](https://evil.example)" not in text
        assert "**bold**" not in text
        assert r"\[provenance\]" in text
    finally:
        store.close()


def test_historical_disabled_targets_are_marked_not_applicable(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        old = _mount(store, started=50.0, ended=81.0)
        _samples(store, old, start=50.0, count=1)
        latest = _mount(store, started=100.0, ended=131.0)
        _samples(store, latest, start=100.0)
        result = write_monitor_report(
            store,
            _request(
                start=0.0,
                end=200.0,
                range_mode="lifetime",
                probe_targets=ProbeTargets(wan="", dns="", http_url=""),
            ),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "WAN 不适用" in text
        assert "DNS 不适用" in text
        assert "HTTP 不适用" in text
        assert "实测 1/1" in text
    finally:
        store.close()


def test_late_observation_without_rx_does_not_claim_suppressed_rx(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=50.0, ended=81.0)
        _samples(store, mount_id, start=50.0)
        store.write_business_attempts(
            [
                BusinessAttempt(
                    attempt_id="running-without-rx",
                    run_id="run-1",
                    device_id="A",
                    client_type="wireless",
                    index=0,
                    mac=MAC,
                    mount_id=mount_id,
                    target_host="example.com",
                    queued_at=60.0,
                    started_at=60.0,
                    finished_at=None,
                    observed_at=120.0,
                    status="running",
                    exit_code=None,
                    rx_bytes_delta=None,
                )
            ]
        )
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.verdict == "inconclusive"
        assert "截止时 RX 未确认" in text
        assert "RX 截止后观测未纳入" not in text
    finally:
        store.close()


def _state_samples(mount_id, states, start=0.0, step=5.0):
    rows = []
    for offset, state in enumerate(states):
        timestamp = start + offset * step
        rows.append(
            {
                "ts": timestamp,
                "device_id": "A",
                "device_host": "192.0.2.10",
                "device_name": "设备A",
                "client_type": "wireless",
                "index": 0,
                "iface": "phy1-sta0",
                "mac": MAC,
                "state": state,
                "ip": "198.51.100.2" if state == "online" else "",
                "ping_dut_loss": 0.0,
                "ping_dut_rtt": 10.0,
                "ping_wan_loss": 0.0,
                "ping_wan_rtt": 20.0,
                "dns_ok": True,
                "dns_ms": 10.0,
                "http_code": 200,
                "http_ms": 20.0,
                "rx_bytes": 100 + offset,
                "tx_bytes": 100 + offset,
                "report_mount_id": mount_id,
                "report_observed_at": timestamp,
            }
        )
    return rows


def test_first_and_gapped_disconnect_are_explicit_failures(tmp_path):
    first_store = MonitorStore(tmp_path / "first.sqlite")
    try:
        mount_id = _mount(first_store, started=0.0, ended=100.0)
        first_store.insert(_state_samples(mount_id, ["disconnect"] + ["online"] * 19))
        result = write_monitor_report(
            first_store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "first-reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.verdict == "fail"
        assert "断开样本 1" in text
    finally:
        first_store.close()

    gap_store = MonitorStore(tmp_path / "gap.sqlite")
    try:
        mount_id = _mount(gap_store, started=0.0, ended=120.0)
        rows = _state_samples(mount_id, ["online"] * 5, start=0.0)
        disconnect = _state_samples(mount_id, ["disconnect"], start=35.0)[0]
        later = _state_samples(mount_id, ["online"] * 16, start=40.0)
        gap_store.insert(rows + [disconnect] + later)
        result = write_monitor_report(
            gap_store,
            _request(start=0.0, end=120.0, accepted_at=2000.0),
            tmp_path / "gap-reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.verdict == "fail"
        assert "断开样本 1" in text
    finally:
        gap_store.close()


def test_five_unknown_samples_fail_association(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=100.0)
        store.insert(_state_samples(mount_id, ["unknown"] * 5))
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.verdict == "fail"
        assert "有 IPv4 在线比例 0.0%" in text
    finally:
        store.close()


def test_failure_reason_is_first_and_sample_count_threshold_is_explicit(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=100.0)
        rows = _state_samples(mount_id, ["online"] * 4)
        for row in rows:
            row["ping_wan_loss"] = 1.0
            row["ping_wan_rtt"] = None
        store.insert(rows)
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        failure_line = next(
            line
            for line in text.splitlines()
            if "失败客户端" not in line and "WAN 成功率 0.0%" in line
        )
        assert failure_line.index("WAN 成功率 0.0%") < failure_line.index("样本数 4")
        assert "实际 4 个，要求至少 5 个" in text
        assert "实际 100.0%，阈值 90.0%" not in text
    finally:
        store.close()


def test_successful_download_evidence_includes_audit_fields(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=50.0, ended=81.0)
        _samples(store, mount_id, start=50.0)
        store.write_business_attempts(
            [
                BusinessAttempt(
                    attempt_id="success-attempt",
                    run_id="run-1",
                    device_id="A",
                    client_type="wireless",
                    index=0,
                    mac=MAC,
                    mount_id=mount_id,
                    target_host="example.com",
                    queued_at=60.0,
                    started_at=60.0,
                    finished_at=80.0,
                    observed_at=80.0,
                    status="success",
                    exit_code=0,
                    rx_bytes_delta=123,
                )
            ]
        )
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "success-attempt" in text
        assert "退出码 0" in text
        assert "接口 RX 增量: 123 B" in text
        assert "确认于" in text
    finally:
        store.close()


def test_first_screen_client_labels_include_device_name(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=50.0, ended=81.0)
        _samples(store, mount_id, start=50.0, bad=True)
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "设备A wireless \\#0" in text
    finally:
        store.close()


def test_consecutive_disconnect_samples_use_sample_unit(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=100.0)
        store.insert(_state_samples(mount_id, ["online"] + ["disconnect"] * 3 + ["online"] * 16))
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "断开样本 3" in text and "断开次数 1" in text
        assert "实际 3 个，要求 0 个" in text
        assert "实际 3 次，要求 0 次" not in text
        assert "断开样本 断开样本" not in text
        assert "断开 断开次数" not in text
    finally:
        store.close()
