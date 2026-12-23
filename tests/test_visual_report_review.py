from __future__ import annotations

import re
import sqlite3
import threading

from bpi_vif_manager.webapp.jobs import JobCancelledError
from bpi_vif_manager.webapp.monitor import MonitorStore
from bpi_vif_manager.webapp.monitor_report import ReportRequest, write_monitor_report
from bpi_vif_manager.webapp.report_charts import (
    ChartEvent,
    TrendPoint,
    TrendSeries,
    render_line_chart_svg,
)
from bpi_vif_manager.webapp.report_model import BusinessAttempt, ClientIdentity

MAC = "02:00:00:00:00:01"


def _request(**overrides):
    values = {
        "device_ids": ("A",),
        "device_names": {"A": "设备A"},
        "client_type": "wireless",
        "start": 0.0,
        "end": 100.0,
        "accepted_at": 2000.0,
        "expected_interval_s": 5.0,
    }
    values.update(overrides)
    return ReportRequest(**values)


def _mount(store, *, started=10.0, ended=81.0, mac=MAC, source="created"):
    mount_id = store.observe_mounts(
        "A",
        "wireless",
        [ClientIdentity(0, mac, radio="radio0", ssid="lab")],
        observed_at=started,
        source=source,
        complete=False,
    )[0]
    conn = sqlite3.connect(store.path)
    try:
        conn.execute(
            "UPDATE client_mounts SET ended_at = ?, end_source = 'deleted' WHERE mount_id = ?",
            (ended, mount_id),
        )
        conn.commit()
    finally:
        conn.close()
    return mount_id


def _row(mount_id, observed_at, **overrides):
    value = {
        "ts": observed_at,
        "report_observed_at": observed_at,
        "report_mount_id": mount_id,
        "device_id": "A",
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
        "dns_ms": 5.0,
        "http_code": 200,
        "http_ms": 20.0,
        "rx_bps": 1_250_000.0,
        "tx_bps": 625_000.0,
        "rx_bytes": 100 + int(observed_at) * 1250,
        "tx_bytes": 100 + int(observed_at) * 625,
    }
    value.update(overrides)
    return value


def test_mismatched_mac_sample_does_not_contaminate_exact_trends(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert(
            [
                _row(mount_id, 20.0),
                _row(mount_id, 25.0, mac="02:00:00:00:00:02"),
            ]
        )
        result = write_monitor_report(
            store, _request(), tmp_path / "reports", cancelled=lambda: False
        )
        html = open(result.html_path, encoding="utf-8").read()
        readouts = {item["label"]: item["value"] for item in result.readouts}
        assert "未归属 1" in open(result.path, encoding="utf-8").read()
        assert readouts["DUT 网关成功率"] == "100%"
        assert '"value": "100%"' in html
    finally:
        store.close()


def test_invalid_counter_gap_throughput_is_not_plotted(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=100.0)
        store.insert(
            [
                _row(
                    mount_id,
                    0.0,
                    rx_bps=8_000_000.0,
                    tx_bps=4_000_000.0,
                    rx_bytes=100,
                    tx_bytes=100,
                ),
                _row(
                    mount_id,
                    25.0,
                    rx_bps=8_000_000.0,
                    tx_bps=4_000_000.0,
                    rx_bytes=200,
                    tx_bytes=200,
                ),
            ]
        )
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, expected_interval_s=5.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert "64.0" not in html
    finally:
        store.close()


def test_javascript_selection_readouts_use_weighted_counts(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        rows = [_row(mount_id, 20.0 + index) for index in range(3)]
        rows.extend(
            [
                _row(mount_id, 25.0, ping_dut_loss=1.0, ping_dut_rtt=None),
                _row(mount_id, 26.0, ping_dut_loss=1.0, ping_dut_rtt=None),
            ]
        )
        store.insert(rows)
        result = write_monitor_report(
            store, _request(), tmp_path / "reports", cancelled=lambda: False
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert '"label": "DUT 网关成功率", "value": "60%"' in html
    finally:
        store.close()


def test_missing_period_uses_frozen_interval_and_keeps_window_boundaries():
    series = [
        TrendSeries(
            "dut_success",
            "DUT 网关成功率",
            "%",
            "#a45f00",
            (TrendPoint(0.0, 100.0), TrendPoint(360.0, 99.0)),
            gap_limit_s=120.0,
        )
    ]
    svg = render_line_chart_svg(
        "连接成功率",
        series,
        window_start=0.0,
        window_end=86400.0,
    )
    assert svg.count("<path") == 0
    assert "01-02" in svg


def test_empty_scoped_dut_and_generation_labels_are_complete(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        first = _mount(store, started=10.0, ended=41.0)
        second_mac = "02:00:00:00:00:02"
        second = _mount(store, started=50.0, ended=81.0, mac=second_mac)
        store.insert([_row(first, 20.0), _row(second, 60.0, mac=second_mac)])
        result = write_monitor_report(
            store,
            _request(device_ids=("A", "B"), device_names={"A": "设备A", "B": "设备B"}),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert '"label": "设备B"' in html
        assert "1970-01-01T00:00:10Z" in html
        assert "1970-01-01T00:00:50Z" in html
    finally:
        store.close()


def test_unconfirmed_gap_and_business_events_are_present(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=None)
        store.insert([_row(mount_id, 0.0), _row(mount_id, 25.0)])
        store.write_business_attempts(
            [
                BusinessAttempt(
                    attempt_id="business-1",
                    run_id="run-1",
                    device_id="A",
                    client_type="wireless",
                    index=0,
                    mac=MAC,
                    mount_id=mount_id,
                    target_host="example.com",
                    queued_at=10.0,
                    started_at=20.0,
                    finished_at=30.0,
                    observed_at=30.0,
                    status="success",
                    exit_code=0,
                    rx_bytes_delta=10,
                )
            ]
        )
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert "挂载尚未确认结束" in html
        assert "采样空档" in html
        assert "业务排队" in html and "业务结束" in html
    finally:
        store.close()


def test_many_event_labels_remain_inside_chart():
    series = [
        TrendSeries(
            "dut_success",
            "DUT 网关成功率",
            "%",
            "#a45f00",
            (TrendPoint(0.0, 100.0), TrendPoint(100.0, 99.0)),
        )
    ]
    events = [ChartEvent(float(index), "disconnect", "关联断开") for index in range(20)]
    svg = render_line_chart_svg("连接成功率", series, events=events)
    event_y = [
        float(y)
        for y, text in re.findall(r'<text[^>]*y="([0-9.]+)"[^>]*>(.*?)</text>', svg)
        if "关联断开" in text or "另有" in text
    ]
    assert event_y and max(event_y) <= 190
    assert "另有 16 个事件" in svg


def test_dynamic_text_is_escaped_and_verdict_words_are_removed(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert([_row(mount_id, 20.0)])
        result = write_monitor_report(
            store,
            _request(device_names={"A": "PASS 失败 DUT_lab <A>&"}),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        markdown = open(result.path, encoding="utf-8").read()
        html = open(result.html_path, encoding="utf-8").read()
        for text in (markdown, html):
            assert "PASS" not in text and "失败" not in text
        assert "DUT_lab &lt;A&gt;&amp;" in html
        assert "\\<" not in html and "\\&amp;" not in html
    finally:
        store.close()


def test_html_metadata_and_exact_provenance_are_complete(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        discovered = _mount(store, source="discovered")
        store.insert([_row(discovered, 20.0)])
        result = write_monitor_report(
            store, _request(), tmp_path / "reports", cancelled=lambda: False
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert "请求时间" in html and "挂载 1" in html and "原始采样 1" in html
        assert "精确归属（已纳入趋势）" in html
        assert "主要 IP" in html and "采样空档" in html and "计数器空档" in html
    finally:
        store.close()


def test_official_reports_are_not_visible_during_generation(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert([_row(mount_id, 20.0)])
        entered = threading.Event()
        release = threading.Event()
        from bpi_vif_manager.webapp import monitor_report

        original = monitor_report._build_report

        def blocked_build(*args, **kwargs):
            entered.set()
            release.wait(2)
            return original(*args, **kwargs)

        monitor_report._build_report = blocked_build
        errors = []

        def generate():
            try:
                write_monitor_report(
                    store, _request(), tmp_path / "reports", cancelled=lambda: False
                )
            except BaseException as error:
                errors.append(error)

        worker = threading.Thread(target=generate)
        worker.start()
        assert entered.wait(2)
        report_dir = tmp_path / "reports"
        assert not list(report_dir.glob("fleet-monitor-report-*.md"))
        assert not list(report_dir.glob("fleet-monitor-report-*.html"))
        release.set()
        worker.join(2)
        assert not errors
    finally:
        store.close()


def test_temporary_file_failure_leaves_no_official_markdown(tmp_path, monkeypatch):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert([_row(mount_id, 20.0)])
        from bpi_vif_manager.webapp import monitor_report

        real_mkstemp = monitor_report.tempfile.mkstemp
        calls = 0

        def failing_mkstemp(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise PermissionError("temporary file denied")
            return real_mkstemp(*args, **kwargs)

        monkeypatch.setattr(monitor_report.tempfile, "mkstemp", failing_mkstemp)
        try:
            write_monitor_report(store, _request(), tmp_path / "reports", cancelled=lambda: False)
        except PermissionError:
            pass
        assert not list((tmp_path / "reports").glob("fleet-monitor-report-*.md"))
        assert not list((tmp_path / "reports").glob("fleet-monitor-report-*.html"))
    finally:
        store.close()


def test_cancellation_after_first_replace_publishes_nothing(tmp_path, monkeypatch):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert([_row(mount_id, 20.0)])
        from bpi_vif_manager.webapp import monitor_report

        cancelled = {"value": False}
        real_replace = monitor_report.os.replace

        def replace_then_cancel(source, destination):
            real_replace(source, destination)
            cancelled["value"] = True

        monkeypatch.setattr(monitor_report.os, "replace", replace_then_cancel)
        try:
            write_monitor_report(
                store, _request(), tmp_path / "reports", cancelled=lambda: cancelled["value"]
            )
            raise AssertionError("expected cancellation")
        except JobCancelledError:
            pass
        assert not list((tmp_path / "reports").glob("fleet-monitor-report-*.md"))
        assert not list((tmp_path / "reports").glob("fleet-monitor-report-*.html"))
    finally:
        store.close()
