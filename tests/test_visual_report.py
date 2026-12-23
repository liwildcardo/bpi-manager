from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from bpi_vif_manager.webapp.monitor import MonitorStore
from bpi_vif_manager.webapp.monitor_report import ReportRequest, write_monitor_report
from bpi_vif_manager.webapp.report_model import ClientIdentity

MAC = "02:00:00:00:00:01"


def _request(**overrides) -> ReportRequest:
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


def _mount(store, *, started=10.0, ended=81.0, mac=MAC):
    mount_id = store.observe_mounts(
        "A",
        "wireless",
        [ClientIdentity(0, mac, radio="radio0", ssid="lab")],
        observed_at=started,
        source="created",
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


def _samples(store, mount_id, *, mac=MAC):
    store.insert(
        [
            {
                "ts": 20.0 + offset * 5.0,
                "report_observed_at": 20.0 + offset * 5.0,
                "report_mount_id": mount_id,
                "device_id": "A",
                "device_name": "设备A",
                "client_type": "wireless",
                "index": 0,
                "iface": "phy1-sta0",
                "mac": mac,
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
                "rx_bytes": 100 + offset * 1250,
                "tx_bytes": 100 + offset * 625,
            }
            for offset in range(4)
        ]
    )


def _report(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        _samples(store, mount_id)
        result = write_monitor_report(
            store,
            _request(),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        markdown = open(result.path, encoding="utf-8").read()
        html = open(result.html_path, encoding="utf-8").read()
        return result, markdown, html
    finally:
        store.close()


def _report_data(html: str) -> dict:
    match = re.search(r"const reportData = (\{.*?\});", html)
    assert match is not None
    return json.loads(match.group(1))


def test_reports_are_data_only_and_allow_success_rate_labels(tmp_path):
    _result, markdown, html = _report(tmp_path)
    for text in (markdown, html):
        for word in ("失败", "通过", "待确认", "PASS", "FAIL"):
            assert word not in text
        assert "成功率" in text


def test_html_has_four_trend_charts_and_links_to_markdown_evidence(tmp_path):
    result, markdown, html = _report(tmp_path)
    assert "<svg" in html and "</svg>" in html
    assert "#ffffff" in html or "background:#fff" in html
    assert "连接成功率" in html
    assert "RTT" in html
    assert "吞吐速率" in html
    assert "事件时间线" in html and "全报告采样与证据" in html
    assert "<table" not in html
    assert f'href="{Path(result.path).name}"' in html
    assert "## 挂载观察" in markdown
    for metric in ("success", "rtt", "loss", "throughput"):
        assert re.search(rf'id="chart-{metric}"[^>]*>(?:<div[^>]*>)?<svg', html)
    assert "<script src=" not in html
    assert '<link rel="stylesheet"' not in html
    assert 'href="http' not in html and 'src="http' not in html


def test_html_client_data_is_safe_json_and_generation_specific(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        first = _mount(store, mac=MAC)
        _samples(store, first, mac=MAC)
        second_mac = "02:00:00:00:00:02"
        second = _mount(store, started=50.0, ended=81.0, mac=second_mac)
        _samples(store, second, mac=second_mac)
        result = write_monitor_report(
            store,
            _request(device_names={"A": "设备</script><script>alert(1)</script>"}),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert first in html and second in html
        assert "</script><script>alert(1)</script>" not in html
        assert "\\u003c/script" in html
    finally:
        store.close()


def test_html_markdown_pair_publication_is_atomic(tmp_path, monkeypatch):
    import bpi_vif_manager.webapp.monitor_report as monitor_report

    store = MonitorStore(tmp_path / "monitor.sqlite")
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "existing.md").write_text("old markdown", encoding="utf-8")
    (reports / "existing.html").write_text("old html", encoding="utf-8")
    mount_id = _mount(store)
    _samples(store, mount_id)
    real_replace = monitor_report.os.replace
    calls = []

    def replace_once(source, destination):
        calls.append((source, destination))
        if len(calls) == 2:
            raise OSError("second publish failed")
        return real_replace(source, destination)

    monkeypatch.setattr(monitor_report.os, "replace", replace_once)
    try:
        with pytest.raises(OSError, match="second publish failed"):
            write_monitor_report(store, _request(), reports, cancelled=lambda: False)
        assert (reports / "existing.md").read_text(encoding="utf-8") == "old markdown"
        assert (reports / "existing.html").read_text(encoding="utf-8") == "old html"
        assert {path.name for path in reports.iterdir()} == {"existing.md", "existing.html"}
    finally:
        store.close()


def test_result_path_remains_markdown_and_html_path_is_added(tmp_path):
    result, _markdown, _html = _report(tmp_path)
    assert result.path.endswith(".md")
    assert result.html_path.endswith(".html")


def test_created_discovered_and_old_generations_are_selectable(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        old = _mount(store, started=10.0, ended=41.0)
        _samples(store, old)
        new_mac = "02:00:00:00:00:02"
        new = store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(0, new_mac, radio="radio0", ssid="lab")],
            observed_at=50.0,
            source="discovered",
            complete=False,
        )[0]
        conn = sqlite3.connect(store.path)
        try:
            conn.execute(
                (
                    "UPDATE client_mounts SET ended_at = 81.0, "
                    "end_source = 'deleted' WHERE mount_id = ?"
                ),
                (new,),
            )
            conn.commit()
        finally:
            conn.close()
        _samples(store, new, mac=new_mac)
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        data = _report_data(html)
        mount_ids = {item["mountId"] for item in data["clientSelections"]}
        assert {old, new} <= mount_ids
        assert f'value="{old}"' in html and f'value="{new}"' in html
        assert '<select id="client-select">' in html
    finally:
        store.close()


def test_events_and_chart_values_are_consistent_with_samples(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=10.0, ended=81.0)
        _samples(store, mount_id)
        disconnect = {
            "ts": 45.0,
            "report_observed_at": 45.0,
            "report_mount_id": mount_id,
            "device_id": "A",
            "device_name": "设备A",
            "client_type": "wireless",
            "index": 0,
            "iface": "phy1-sta0",
            "mac": MAC,
            "state": "disconnect",
            "ip": "",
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
            "rx_bytes": 5200,
            "tx_bytes": 2700,
        }
        store.insert([disconnect])
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        data = _report_data(html)
        readouts = {item["label"]: item["value"] for item in data["dutSelections"][0]["readouts"]}
        events = data["dutSelections"][0]["events"]
        assert readouts["DUT 网关成功率"] == "100%"
        assert readouts["WAN 平均 RTT"] == "20 ms"
        assert readouts["接收平均速率"] == "10 Mbps"
        assert any(event["kind"] == "disconnect" and event["at"] == 45.0 for event in events)
        assert "关联断开" in html
        assert "100%" in html and "10 ms" in html and "20 ms" in html
        assert "10 Mbps" in html and "5 Mbps" in html
    finally:
        store.close()


def test_discovered_mounts_contribute_to_key_readings(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        discovered = store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(0, MAC, radio="radio0", ssid="lab")],
            observed_at=10.0,
            source="discovered",
            complete=False,
        )[0]
        conn = sqlite3.connect(store.path)
        try:
            conn.execute(
                (
                    "UPDATE client_mounts SET ended_at = 81.0, "
                    "end_source = 'deleted' WHERE mount_id = ?"
                ),
                (discovered,),
            )
            conn.commit()
        finally:
            conn.close()
        _samples(store, discovered)
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        readouts = {item["label"]: item["value"] for item in result.readouts}
        assert readouts["DUT 网关成功率"] == "100%"
        assert readouts["WAN 平均 RTT"] == "20 ms"
        assert readouts["接收平均速率"] == "10 Mbps"
    finally:
        store.close()
