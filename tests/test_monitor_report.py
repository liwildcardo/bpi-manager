"""Lifetime monitoring report attribution, statistics, and file publication."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import pytest

import bpi_vif_manager.webapp.monitor_report as monitor_report
from bpi_vif_manager.webapp.jobs import JobCancelledError
from bpi_vif_manager.webapp.monitor import RAW_RETENTION_S, MonitorStore
from bpi_vif_manager.webapp.monitor_report import ReportRequest, write_monitor_report
from bpi_vif_manager.webapp.report_model import BusinessAttempt, ClientIdentity

MAC_A = "02:00:00:00:00:0a"


def _sample(ts: float, observed_at: float, mount_id: str | None, **overrides) -> dict:
    row = {
        "ts": ts,
        "device_id": "A",
        "device_host": "192.0.2.10",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": 0,
        "iface": "phy1-sta0",
        "mac": MAC_A,
        "state": "online",
        "ip": "198.51.100.2",
        "report_mount_id": mount_id,
        "report_observed_at": observed_at,
    }
    row.update(overrides)
    return row


def _request(**overrides) -> ReportRequest:
    values = {
        "device_ids": ("A",),
        "device_names": {"A": "设备A"},
        "client_type": "wireless",
        "start": 100.0,
        "end": 150.0,
        "accepted_at": 160.0,
        "expected_interval_s": 5.0,
    }
    values.update(overrides)
    return ReportRequest(**values)


def _mount_section(text: str, mount_id: str) -> str:
    return [line for line in text.splitlines() if mount_id in line][-1]


def _build_in_snapshot(store: MonitorStore, request: ReportRequest):
    with store.report_snapshot() as conn:
        return monitor_report._build_report(
            conn,
            request,
            lambda: False,
            markdown_filename="report.md",
        )


def _dut_point(build, mount_id: str):
    selection = next(
        item for item in build.trend_data.client_selections if item.mount_id == mount_id
    )
    series = next(item for item in selection.charts.success_rate if item.key == "dut_success")
    return next(point for point in series.points if point.y is not None)


def test_report_keeps_raw_samples_in_partial_retention_boundary_minute(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        base = 1_800_000_000.0
        accepted_at = base + 30 + RAW_RETENTION_S
        mount = store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(0, MAC_A, radio="radio0", ssid="lab")],
            observed_at=base,
            source="created",
            complete=False,
        )[0]
        store.insert(
            [
                _sample(
                    base + 35,
                    base + 35,
                    mount,
                    ping_dut_loss=0.0,
                    ping_dut_rtt=10.0,
                ),
                _sample(
                    base + 45,
                    base + 45,
                    mount,
                    ping_dut_loss=0.0,
                    ping_dut_rtt=12.0,
                ),
            ]
        )
        request = _request(
            start=base + 31,
            end=base + 55,
            accepted_at=accepted_at,
        )

        build = _build_in_snapshot(store, request)

        assert build.raw_samples == 2
        assert build.rollup_rows == 0
        point = _dut_point(build, mount)
        assert point.first_observed == base + 35
        assert point.last_observed == base + 45
        assert "边界分钟" in build.markdown and "原始采样" in build.markdown
    finally:
        store.close()


def test_report_counts_full_retention_boundary_minute_once(tmp_path):
    base = 1_800_000_000.0
    accepted_at = base + 30 + RAW_RETENTION_S
    request = _request(start=base, end=base + 60, accepted_at=accepted_at)
    store = MonitorStore(tmp_path / "full-minute.sqlite")
    try:
        mount = store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(0, MAC_A, radio="radio0", ssid="lab")],
            observed_at=base,
            source="created",
            complete=False,
        )[0]
        store.insert(
            [
                _sample(
                    base + 35,
                    base + 35,
                    mount,
                    ping_dut_loss=0.0,
                    ping_dut_rtt=10.0,
                ),
                _sample(
                    base + 45,
                    base + 45,
                    mount,
                    ping_dut_loss=0.0,
                    ping_dut_rtt=12.0,
                ),
            ]
        )

        build = _build_in_snapshot(store, request)

        assert build.raw_samples == 0
        assert build.rollup_rows == 1
    finally:
        store.close()

    second_store = MonitorStore(tmp_path / "per-key.sqlite")
    try:
        mount0 = second_store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(0, MAC_A, radio="radio0", ssid="lab")],
            observed_at=base,
            source="created",
            complete=False,
        )[0]
        mount1 = second_store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(1, "02:00:00:00:00:0b", radio="radio0", ssid="lab")],
            observed_at=base,
            source="created",
            complete=False,
        )[1]
        second_store.insert(
            [
                _sample(
                    base + 35,
                    base + 35,
                    mount0,
                    ping_dut_loss=0.0,
                    ping_dut_rtt=10.0,
                ),
                _sample(
                    base + 35,
                    base + 35,
                    mount1,
                    index=1,
                    mac="02:00:00:00:00:0b",
                    ping_dut_loss=0.0,
                    ping_dut_rtt=12.0,
                ),
            ]
        )
        import sqlite3

        conn = sqlite3.connect(tmp_path / "per-key.sqlite")
        try:
            conn.execute('DELETE FROM samples_1m WHERE "index" = 1')
            conn.commit()
        finally:
            conn.close()

        build = _build_in_snapshot(second_store, request)

        assert build.rollup_rows == 1
        assert build.raw_samples == 1
        assert _dut_point(build, mount1).first_observed == base + 35
    finally:
        second_store.close()


def test_report_splits_mounts_and_labels_legacy_samples(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        identity = ClientIdentity(0, MAC_A, radio="radio0", ssid="实验室")
        first = store.observe_mounts(
            "A", "wireless", [identity], observed_at=310.0, source="created", complete=False
        )[0]
        store.observe_mounts(
            "A", "wireless", [], observed_at=330.0, source="deleted", complete=True
        )
        second = store.observe_mounts(
            "A", "wireless", [identity], observed_at=330.0, source="created", complete=False
        )[0]
        store.observe_mounts(
            "A", "wireless", [], observed_at=390.0, source="deleted", complete=True
        )
        store.insert(
            [
                _sample(320.0, 320.0, first),
                _sample(330.0, 330.0, first),
                _sample(329.0, 330.0, second),
                _sample(331.0, 331.0, "unknown-generation"),
                _sample(350.0, 350.0, None, report_observed_at=None),
            ]
        )
        store.insert([_sample(240.0, 240.0, None)])
        # Ensure the deliberately injected old minute is distinct from raw evidence.
        import sqlite3

        conn = sqlite3.connect(tmp_path / "monitor.sqlite")
        try:
            conn.execute("DELETE FROM samples WHERE ts = 240.0")
            conn.commit()
        finally:
            conn.close()

        result = write_monitor_report(
            store,
            _request(start=200.0, end=400.0, accepted_at=7 * 86400.0 + 300.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.mounts == 2
        assert result.raw_samples == 5
        assert result.rollup_rows == 1
        assert result.report_from == 200.0 and result.report_to == 400.0
        assert "原始采样: 5" in text
        assert "历史 1，未归属 2" in text
        assert "历史原始样本观察时段" in text
        assert "未归属原始样本观察时段" in text
        assert f"| {first} |" in _mount_section(text, first) and "| 1 |" in _mount_section(
            text, first
        )
        assert f"| {second} |" in _mount_section(text, second) and "| 1 |" in _mount_section(
            text, second
        )
    finally:
        store.close()


def test_report_preserves_missing_zero_and_counter_reset(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount = store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(0, MAC_A, radio="radio0", ssid="lab")],
            observed_at=100.0,
            source="created",
            complete=False,
        )[0]
        store.insert(
            [
                _sample(
                    100.0,
                    100.0,
                    mount,
                    state="online",
                    ping_dut_loss=1.0,
                    ping_wan_loss=1.0,
                    http_code=0,
                    rx_bytes=100,
                    tx_bytes=10,
                ),
                _sample(
                    105.0,
                    105.0,
                    mount,
                    state="disconnect",
                    ping_dut_loss=0.0,
                    ping_dut_rtt=20.0,
                    ping_wan_loss=0.0,
                    ping_wan_rtt=20.0,
                    http_code=200,
                    http_ms=20.0,
                    rx_bytes=160,
                    tx_bytes=30,
                ),
                _sample(
                    110.0,
                    110.0,
                    mount,
                    state="disconnect",
                    ping_dut_loss=None,
                    ping_wan_loss=None,
                    http_code=None,
                    http_ms=30.0,
                    rx_bytes=3,
                    tx_bytes=2,
                ),
                _sample(
                    115.0,
                    115.0,
                    mount,
                    state="online",
                    ping_dut_loss=0.5,
                    ping_dut_rtt=30.0,
                    ping_wan_loss=1.0,
                    dns_ok=False,
                    dns_ms=0.0,
                    rx_bytes=23,
                    tx_bytes=12,
                ),
                _sample(
                    130.0,
                    130.0,
                    mount,
                    state="online",
                    ping_dut_loss=0.0,
                    ping_dut_rtt=10.0,
                    ping_wan_loss=1.0,
                    dns_ok=True,
                    dns_ms=10.0,
                    rx_bytes=100,
                    tx_bytes=100,
                ),
            ]
        )
        result = write_monitor_report(
            store,
            _request(start=100.0, end=140.0, accepted_at=200.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert "37.5%" in text and "20 ms" in text
        assert "75%" in text and "HTTP 可达率" in text
        assert "在线 3；无地址 0；未关联 2；未知 0" in text
        assert "2/1" in text
        assert "接口 RX 增量" in text and "80 B" in text
    finally:
        store.close()


def test_report_retention_cut_and_clipped_business_attempt(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount = store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(0, MAC_A, radio="radio0", ssid="lab")],
            observed_at=0.0,
            source="created",
            complete=False,
        )[0]
        # accepted_at = 7 days + 90 seconds: raw retention cut is 90, raw starts 120.
        accepted_at = 7 * 86400.0 + 90.0
        store.insert(
            [
                _sample(10.0, 10.0, mount),
                _sample(70.0, 70.0, mount),
                _sample(130.0, 130.0, mount),
            ]
        )
        attempts = [
            BusinessAttempt(
                attempt_id="late-success",
                run_id="run",
                device_id="A",
                client_type="wireless",
                index=0,
                mac=MAC_A,
                mount_id=mount,
                target_host="example.com",
                queued_at=110.0,
                started_at=110.0,
                finished_at=220.0,
                observed_at=220.0,
                status="success",
                exit_code=0,
                rx_bytes_delta=100,
            ),
            BusinessAttempt(
                attempt_id="clipped-attempt",
                run_id="run",
                device_id="A",
                client_type="wireless",
                index=0,
                mac=MAC_A,
                mount_id=mount,
                target_host="example.com",
                queued_at=5.0,
                started_at=5.0,
                finished_at=150.0,
                observed_at=150.0,
                status="success",
                exit_code=0,
                rx_bytes_delta=81,
            ),
            BusinessAttempt(
                attempt_id="unconfirmed-old",
                run_id="run",
                device_id="A",
                client_type="wireless",
                index=0,
                mac=MAC_A,
                mount_id=mount,
                target_host="example.com",
                queued_at=100.0,
                started_at=110.0,
                observed_at=160.0,
                status="running",
                rx_bytes_delta=20,
            ),
        ]
        store.write_business_attempts(attempts)
        result = write_monitor_report(
            store,
            _request(start=10.0, end=200.0, accepted_at=accepted_at),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.raw_samples == 1
        assert result.rollup_rows == 1
        assert result.attempts == 3
        assert "部分历史分钟已省略" in text
        assert "历史汇总" in text and "原始采样自 1970-01-01T00:02:00Z 起" in text
        assert result.verdict == "inconclusive"
        assert result.dut_verdicts[0]["status"] == "inconclusive"
        assert "40.5" not in text
    finally:
        store.close()


class _FailingWriter:
    def __init__(self, path) -> None:
        self._file = path.open("w", encoding="utf-8", newline="\n")

    def __enter__(self):
        return self

    def write(self, text):
        self._file.write(text[:1])
        self._file.flush()
        raise OSError("disk full")

    def __exit__(self, exc_type, exc, tb):
        self._file.close()


def test_report_atomic_output_and_markdown_escaping(tmp_path, monkeypatch):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        identity = ClientIdentity(
            0,
            MAC_A,
            radio="radio0",
            ssid="lab|\n<script>alert(1)</script>`tick`",
        )
        mount = store.observe_mounts(
            "A", "wireless", [identity], observed_at=100.0, source="created", complete=False
        )[0]
        store.insert([_sample(110.0, 110.0, mount)])
        store.insert_event(
            {"ts": 110.0, "device_id": "A", "level": "INFO", "text": "LOG_BODY_SECRET"}
        )
        store.write_business_attempts(
            [
                BusinessAttempt(
                    attempt_id="host-attempt",
                    run_id="run",
                    device_id="A",
                    client_type="wireless",
                    index=0,
                    mac=MAC_A,
                    mount_id=mount,
                    target_host="https://user:password@example.com/file?secret=QUERY_SECRET",
                    queued_at=110.0,
                    started_at=110.0,
                    observed_at=110.0,
                    status="running",
                )
            ]
        )
        request = _request(device_names={"A": "A|<b>name</b>\nline2"})
        directory = tmp_path / "reports"

        def generate():
            return write_monitor_report(store, request, directory, cancelled=lambda: False)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [future.result() for future in [pool.submit(generate), pool.submit(generate)]]
        assert results[0].path != results[1].path
        assert all(
            re.fullmatch(
                r"fleet-monitor-report-\d{8}-\d{6}-[0-9a-f]{8}\.md",
                r.path.split("\\")[-1].split("/")[-1],
            )
            for r in results
        )
        paths_before = {path.name for path in directory.iterdir()}
        text = open(results[0].path, encoding="utf-8").read()
        assert "A\\|&lt;b&gt;name&lt;/b&gt; line2" in text
        assert "lab\\| &lt;script&gt;alert\\(1\\)&lt;/script&gt;\\`tick\\`" in text
        assert "<script>" not in text and "<b>" not in text
        assert "LOG_BODY_SECRET" not in text and "QUERY_SECRET" not in text
        assert "https://user:password" not in text
        assert "接口 RX 增量" in text and "| — |" in text

        monkeypatch.setattr(monitor_report, "_open_text", lambda path: _FailingWriter(path))
        with pytest.raises(OSError, match="disk full"):
            generate()
        assert {path.name for path in directory.iterdir()} == paths_before
        with pytest.raises(JobCancelledError):
            write_monitor_report(store, request, directory, cancelled=lambda: True)
        assert {path.name for path in directory.iterdir()} == paths_before
    finally:
        store.close()


def test_report_aggregates_raw_samples_without_emitting_one_line_per_sample(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        store.insert(
            [
                _sample(
                    100.0 + index,
                    100.0 + index,
                    None,
                    report_observed_at=None,
                    ip="198.51.100.2",
                )
                for index in range(1000)
            ]
        )
        result = write_monitor_report(
            store,
            _request(start=100.0, end=1200.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        lines = open(result.path, encoding="utf-8").read().splitlines()
        text = "\n".join(lines)
        assert result.raw_samples == 1000
        assert "原始采样明细" not in text
        assert len(lines) < 100
        assert "1000" in text and "历史原始样本观察时段" in text
    finally:
        store.close()
