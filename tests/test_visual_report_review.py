from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import threading
import tracemalloc
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from bpi_vif_manager.webapp.jobs import JobCancelledError
from bpi_vif_manager.webapp.monitor import MonitorStore
from bpi_vif_manager.webapp.monitor_report import ReportRequest, write_monitor_report
from bpi_vif_manager.webapp.report_charts import (
    ChartEvent,
    TrendPoint,
    TrendSeries,
    _segments,
    build_trend_report,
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
        data = json.loads(re.search(r"const reportData = (\{.*?\});", html).group(1))
        selection_readouts = {
            item["label"]: item["value"] for item in data["dutSelections"][0]["readouts"]
        }
        assert selection_readouts["DUT 网关成功率"] == "100%"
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


def test_normal_adjacent_buckets_remain_connected():
    mount = {
        "mount_id": "m1",
        "device_id": "A",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": 0,
        "mac": MAC,
        "started_at": 0.0,
        "ended_at": 600.0,
    }
    rows = [_row("m1", value) for value in (50.0, 55.0, 60.0, 65.0)]
    data = build_trend_report(
        rows,
        [mount],
        window_start=0.0,
        window_end=600.0,
        expected_interval_s=5.0,
    )
    series = data.dut_selections[0].charts.success_rate[0]
    assert series.gap_limit_s == 10.0
    svg = render_line_chart_svg("连接成功率", [series])
    assert svg.count("<path") == 1


def test_aggregate_gap_uses_samples_from_all_selected_mounts():
    mac1 = "02:00:00:00:00:01"
    mac2 = "02:00:00:00:00:02"

    def mounts():
        return [
            {
                "mount_id": "m1",
                "device_id": "A",
                "device_name": "设备A",
                "client_type": "wireless",
                "index": 0,
                "mac": mac1,
                "started_at": 0.0,
                "ended_at": 180.0,
            },
            {
                "mount_id": "m2",
                "device_id": "A",
                "device_name": "设备A",
                "client_type": "wireless",
                "index": 1,
                "mac": mac2,
                "started_at": 0.0,
                "ended_at": 180.0,
            },
        ]

    observed_times = [float(value) for value in range(50, 130, 5)]
    mount_rows = []
    for observed_at in observed_times:
        if observed_at in (50.0, 55.0, 60.0, 115.0, 120.0, 125.0):
            mount_rows.append(_row("m1", observed_at, index=0, mac=mac1))
        mount_rows.append(_row("m2", observed_at, index=1, mac=mac2))
    data = build_trend_report(
        mount_rows,
        mounts(),
        window_start=0.0,
        window_end=180.0,
        expected_interval_s=5.0,
    )

    def success(selection):
        return next(
            series for series in selection.charts.success_rate if series.key == "dut_success"
        )

    dut = next(selection for selection in data.dut_selections if selection.key == "A")
    aggregate = data.dut_selections[0]
    assert [
        len(segment) for segment in _segments(success(dut).points, success(dut).gap_limit_s)
    ] == [3]
    assert [
        len(segment)
        for segment in _segments(success(aggregate).points, success(aggregate).gap_limit_s)
    ] == [3]
    mount1 = next(selection for selection in data.client_selections if selection.mount_id == "m1")
    assert [
        len(segment) for segment in _segments(success(mount1).points, success(mount1).gap_limit_s)
    ] == [1, 1, 1]

    rtt_only_gap_rows = []
    for observed_at in observed_times:
        for mount_id, index, mac in (("m1", 0, mac1), ("m2", 1, mac2)):
            row = _row(mount_id, observed_at, index=index, mac=mac)
            if 65.0 <= observed_at <= 110.0:
                row["ping_dut_rtt"] = None
            rtt_only_gap_rows.append(row)
    data = build_trend_report(
        rtt_only_gap_rows,
        mounts(),
        window_start=0.0,
        window_end=180.0,
        expected_interval_s=5.0,
    )

    def series(selection, key):
        return next(
            item
            for item in (*selection.charts.success_rate, *selection.charts.probe)
            if item.key == key
        )

    selections = [
        next(item for item in data.client_selections if item.mount_id == "m1"),
        next(item for item in data.dut_selections if item.key == "A"),
        data.dut_selections[0],
    ]
    for selection in selections:
        success_series = series(selection, "dut_success")
        rtt_series = series(selection, "dut_rtt")
        assert [
            len(segment) for segment in _segments(success_series.points, success_series.gap_limit_s)
        ] == [3]
        assert [
            len(segment) for segment in _segments(rtt_series.points, rtt_series.gap_limit_s)
        ] == [1, 1, 1]


def test_report_streams_raw_samples_in_global_observation_order(tmp_path, monkeypatch):
    from bpi_vif_manager.webapp import monitor_report

    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount1 = _mount(store, started=0.0, ended=100.0)
        mac2 = "02:00:00:00:00:02"
        mount2 = store.observe_mounts(
            "A",
            "wireless",
            [ClientIdentity(1, mac2, radio="radio0", ssid="lab")],
            observed_at=0.0,
            source="created",
            complete=False,
        )[1]
        store.insert(
            [
                _row(mount1, 20.0, ts=21.0, index=0, mac=MAC),
                _row(mount2, 20.0, ts=22.0, index=1, mac=mac2),
                _row(mount2, 20.0, ts=20.0, index=1, mac=mac2),
                _row(mount1, 30.0, ts=25.0, index=0, mac=MAC),
            ]
        )
        observed = []
        original = monitor_report.TrendAccumulator

        class RecordingAccumulator(original):
            def add_sample(self, mount_id, row, observed_at):
                observed.append((mount_id, observed_at, row["ts"], row["report_rowid"]))
                super().add_sample(mount_id, row, observed_at)

        monkeypatch.setattr(monitor_report, "TrendAccumulator", RecordingAccumulator)
        with store.report_snapshot() as conn:
            monitor_report._build_report(
                conn,
                _request(start=0.0, end=100.0, accepted_at=2000.0),
                lambda: False,
                markdown_filename="report.md",
            )

        assert observed == [
            (mount2, 20.0, 20.0, 3),
            (mount1, 20.0, 21.0, 1),
            (mount2, 20.0, 22.0, 2),
            (mount1, 30.0, 25.0, 4),
        ]
    finally:
        store.close()


def test_long_observed_gap_breaks_even_when_bucket_starts_are_adjacent():
    mount = {
        "mount_id": "m1",
        "device_id": "A",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": 0,
        "mac": MAC,
        "started_at": 0.0,
        "ended_at": 10800.0,
    }
    rows = [_row("m1", 10.0), _row("m1", 370.0)]
    data = build_trend_report(
        rows,
        [mount],
        window_start=0.0,
        window_end=10800.0,
        expected_interval_s=60.0,
    )
    series = data.dut_selections[0].charts.success_rate[0]
    svg = render_line_chart_svg("连接成功率", [series])
    assert svg.count("<path") == 0


def test_reconnect_before_second_disconnect_preserves_both_events(tmp_path):
    with closing(MonitorStore(tmp_path / "monitor.sqlite")) as store:
        mount_id = _mount(store)
        store.insert(
            [
                _row(mount_id, 15.0),
                _row(mount_id, 20.0, state="disconnect"),
                _row(mount_id, 25.0),
                _row(mount_id, 30.0, state="disconnect"),
                _row(mount_id, 35.0, state="disconnect"),
            ]
        )
        result = write_monitor_report(
            store, _request(), tmp_path / "reports", cancelled=lambda: False
        )
        html = Path(result.html_path).read_text(encoding="utf-8")
        payload = json.loads(re.search(r"const reportData = (\{.*?\});", html).group(1))
        assert [event["at"] for event in payload["events"] if event["kind"] == "disconnect"] == [
            20.0,
            30.0,
        ]


@pytest.mark.parametrize(
    ("expected", "samples", "window_end", "paths"),
    [
        (5.0, (10.0, 15.0, 70.0, 75.0), 600.0, 0),
        (5.0, (55.0, 65.0), 600.0, 1),
        (60.0, (10.0, 370.0), 10800.0, 0),
        (60.0, (10.0, 310.0), 10800.0, 0),
        (5.0, (10.0, 100.0), 600.0, 0),
    ],
)
def test_bucket_resolution_gap_boundaries(expected, samples, window_end, paths):
    mount = {
        "mount_id": "m1",
        "device_id": "A",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": 0,
        "mac": MAC,
        "started_at": 0.0,
        "ended_at": window_end,
    }
    rows = [_row("m1", value) for value in samples]
    data = build_trend_report(
        rows,
        [mount],
        window_start=0.0,
        window_end=window_end,
        expected_interval_s=expected,
    )
    series = data.dut_selections[0].charts.success_rate[0]
    svg = render_line_chart_svg("连接成功率", [series])
    assert svg.count("<path") == paths


def test_global_events_are_available_to_javascript_selection(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=None)
        store.insert([_row(mount_id, 0.0), _row(mount_id, 25.0)])
        store.write_business_attempts(
            [
                BusinessAttempt(
                    attempt_id="running-1",
                    run_id="run-1",
                    device_id="A",
                    client_type="wireless",
                    index=0,
                    mac=MAC,
                    mount_id=mount_id,
                    target_host="example.com",
                    queued_at=10.0,
                    started_at=20.0,
                    finished_at=None,
                    observed_at=30.0,
                    status="running",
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
        data = __import__("json").loads(re.search(r"const reportData = (\{.*?\});", html).group(1))
        kinds = {event["kind"] for event in data["dutSelections"][0]["events"]}
        assert {"mount_unconfirmed", "sample_gap", "business"} <= kinds
        assert "business_unconfirmed" in kinds
        assert "业务尚未确认 running-1" in html
        assert "业务结束 running-1" not in html
    finally:
        store.close()


def test_business_statuses_are_neutral_and_not_blank(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert([_row(mount_id, 20.0)])
        attempts = [
            BusinessAttempt(
                attempt_id="done-1",
                run_id="run-1",
                device_id="A",
                client_type="wireless",
                index=0,
                mac=MAC,
                mount_id=mount_id,
                target_host="example.com",
                queued_at=10.0,
                started_at=15.0,
                finished_at=20.0,
                observed_at=20.0,
                status="success",
                exit_code=0,
                rx_bytes_delta=10,
            ),
            BusinessAttempt(
                attempt_id="stopped-1",
                run_id="run-1",
                device_id="A",
                client_type="wireless",
                index=0,
                mac=MAC,
                mount_id=mount_id,
                target_host="example.com",
                queued_at=10.0,
                started_at=15.0,
                finished_at=21.0,
                observed_at=21.0,
                status="failed",
                exit_code=1,
                rx_bytes_delta=0,
            ),
        ]
        store.write_business_attempts(attempts)
        result = write_monitor_report(
            store, _request(), tmp_path / "reports", cancelled=lambda: False
        )
        text = open(result.path, encoding="utf-8").read()
        assert "已完成" in text and "已停止" in text
        business_lines = [
            line for line in text.splitlines() if "done-1" in line or "stopped-1" in line
        ]
        assert all("成功" not in line and "失败" not in line for line in business_lines)
    finally:
        store.close()


def test_mac_punctuation_variants_have_identical_attribution(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, mac="02:00:00:00:00:01")
        store.insert([_row(mount_id, 20.0, mac="02-00-00-00-00-01")])
        result = write_monitor_report(
            store, _request(), tmp_path / "reports", cancelled=lambda: False
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert "已归属 1，历史 0，未归属 0" in open(result.path, encoding="utf-8").read()
        data = json.loads(re.search(r"const reportData = (\{.*?\});", html).group(1))
        selection_readouts = {
            item["label"]: item["value"] for item in data["dutSelections"][0]["readouts"]
        }
        assert selection_readouts["DUT 网关成功率"] == "100%"
    finally:
        store.close()


def test_concurrent_same_uuid_generation_does_not_overwrite(tmp_path, monkeypatch):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert([_row(mount_id, 20.0)])
        from bpi_vif_manager.webapp import monitor_report

        monkeypatch.setattr(monitor_report, "uuid4", lambda: SimpleNamespace(hex="deadbeef"))
        barrier = threading.Barrier(2)
        original_build = monitor_report._build_report

        def synchronized_build(*args, **kwargs):
            barrier.wait(2)
            return original_build(*args, **kwargs)

        monkeypatch.setattr(monitor_report, "_build_report", synchronized_build)
        results = []

        def generate():
            results.append(
                write_monitor_report(
                    store, _request(), tmp_path / "reports", cancelled=lambda: False
                )
            )

        first = threading.Thread(target=generate)
        second = threading.Thread(target=generate)
        first.start()
        second.start()
        first.join(5)
        second.join(5)
        assert len(results) == 2
        assert len({result.path for result in results}) == 2
        assert len({result.html_path for result in results}) == 2
        for result in results:
            assert open(result.path, encoding="utf-8").read()
            assert open(result.html_path, encoding="utf-8").read()
    finally:
        store.close()


def test_delayed_lock_acquisition_preserves_first_report_on_cancel(tmp_path, monkeypatch):
    from bpi_vif_manager.webapp import monitor_report

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 23, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(monitor_report, "datetime", FixedDateTime)
    monkeypatch.setattr(monitor_report, "uuid4", lambda: SimpleNamespace(hex="deadbeef"))
    directory = tmp_path / "reports"
    with closing(MonitorStore(tmp_path / "monitor.sqlite")) as store:
        first_report = {}
        real_open = monitor_report.os.open
        first_acquisition = True

        def acquire(path, flags, *args, **kwargs):
            nonlocal first_acquisition
            if Path(path).suffix == ".lock" and first_acquisition:
                first_acquisition = False
                result = write_monitor_report(store, _request(), directory, cancelled=lambda: False)
                first_report.update(
                    {
                        Path(name): Path(name).read_bytes()
                        for name in (result.path, result.html_path)
                    }
                )
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr(monitor_report.os, "open", acquire)
        with pytest.raises(JobCancelledError):
            write_monitor_report(store, _request(), directory, cancelled=lambda: bool(first_report))
        assert {path: path.read_bytes() for path in directory.iterdir()} == first_report
        assert len(first_report) == 2


def test_report_aggregates_samples_without_holding_every_row(tmp_path):
    with closing(MonitorStore(tmp_path / "monitor.sqlite")) as store:
        mount_id = _mount(store, started=0.0, ended=None)
        sample_count = 6000
        for offset in range(0, sample_count, 500):
            store.insert([_row(mount_id, i * 5.0) for i in range(offset, offset + 500)])
        request = _request(end=sample_count * 5.0, accepted_at=sample_count * 5.0)
        tracemalloc.start()
        try:
            result = write_monitor_report(
                store, request, tmp_path / "reports", cancelled=lambda: False
            )
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert result.raw_samples == sample_count
        assert peak < 8 * 1024 * 1024


def test_partial_first_bucket_is_clipped_to_window():
    mount = {
        "mount_id": "m1",
        "device_id": "A",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": 0,
        "mac": MAC,
        "started_at": 0.0,
        "ended_at": 600.0,
    }
    rows = [_row("m1", value) for value in (170.0, 175.0, 180.0, 185.0)]
    data = build_trend_report(
        rows,
        [mount],
        window_start=130.0,
        window_end=600.0,
        expected_interval_s=5.0,
    )
    series = data.dut_selections[0].charts.success_rate[0]
    assert series.points[0].x == 130.0
    svg = render_line_chart_svg("连接成功率", [series], window_start=130.0, window_end=600.0)
    assert "M55.0" in svg


def test_default_renderer_window_does_not_divide_by_zero():
    series = [
        TrendSeries(
            "dut_success",
            "DUT 网关成功率",
            "%",
            "#a45f00",
            (TrendPoint(0.0, 100.0), TrendPoint(100.0, 99.0)),
        )
    ]
    assert "<svg" in render_line_chart_svg("连接成功率", series, window_start=0.0, window_end=0.0)


def test_readouts_strip_state_whitespace():
    mount = {
        "mount_id": "m1",
        "device_id": "A",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": 0,
        "mac": MAC,
        "started_at": 0.0,
        "ended_at": 600.0,
    }
    row = _row("m1", 10.0, state=" online ")
    data = build_trend_report(
        [row], [mount], window_start=0.0, window_end=600.0, expected_interval_s=5.0
    )
    readouts = {item["label"]: item["value"] for item in data.dut_selections[0].readouts}
    assert readouts["关联/DHCP 在线比例"] == "100%"


def test_javascript_filters_all_charts_readouts_and_timeline(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store)
        store.insert([_row(mount_id, 20.0), _row(mount_id, 25.0, state="disconnect")])
        result = write_monitor_report(
            store,
            _request(device_ids=("A", "B"), device_names={"A": "设备A", "B": "设备B"}),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        initial_options = re.findall(
            r'<option value="([^"]+)">([^<]*)</option>',
            re.search(r'<select id="dut-select">(.*?)</select>', html).group(1),
        )
        assert [value for value, _label in initial_options] == ["all", "A", "B"]
        script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
        harness = r"""
const vm = require('node:vm');
const fs = require('node:fs');
const script = fs.readFileSync(process.argv[2], 'utf8');
const initialOptions = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
function element(id) {
  return {
    id, value: 'all', innerHTML: '', children: [], listeners: {},
    get options() { return this.children; },
    appendChild(node) { this.children.push(node); },
    addEventListener(name, handler) { this.listeners[name] = handler; },
  };
}
const ids = [
  'dut-select','client-select','active-scope','readouts','chart-success',
  'chart-rtt','chart-loss','chart-throughput','event-list','event-kinds',
  'rtt-readouts','loss-readouts','throughput-readouts'
];
const elements = Object.fromEntries(ids.map(id => [id, element(id)]));
elements['dut-select'].children = initialOptions;
elements['dut-select'].value = 'all';
elements['client-select'].value = 'all';
const document = {
  getElementById(id) { return elements[id]; },
  createElement() { return { value: '', textContent: '' }; },
};
vm.runInNewContext(script, { document, console, Date, JSON, String });
if (elements['dut-select'].children.length !== initialOptions.length) {
  throw new Error('DUT options changed');
}
if (elements['dut-select'].value !== 'all') throw new Error('DUT selection lost');
elements['dut-select'].value = 'A';
elements['dut-select'].listeners.change();
if (elements['dut-select'].children.length !== initialOptions.length) {
  throw new Error('DUT options lost on change');
}
const client = elements['client-select'];
if (client.options.length !== 2) throw new Error('client missing from DUT');
client.value = client.options[1].value;
client.listeners.change();
for (const id of ['chart-success','chart-rtt','chart-loss','chart-throughput']) {
  if (!elements[id].innerHTML.includes('<svg')) throw new Error(id + ' missing');
  elements[id].innerHTML = 'sentinel';
}
if (!elements['event-list'].innerHTML.includes('关联断开')) throw new Error('event missing');
elements['dut-select'].value = 'B';
elements['dut-select'].listeners.change();
if (client.options.length !== 1 || client.value !== 'all') throw new Error('client filter stale');
for (const id of ['chart-success','chart-rtt','chart-loss','chart-throughput']) {
  if (!elements[id].innerHTML.includes('没有可绘制的采样')) throw new Error(id + ' stale');
}
if (elements['event-list'].innerHTML.includes('关联断开')) throw new Error('timeline stale');
if (elements['readouts'].innerHTML.includes('%')) throw new Error('readouts stale');
console.log('OK');
"""
        node = shutil.which("node")
        if node is None:
            pytest.skip("node unavailable")
        script_path = tmp_path / "report-script.js"
        options_path = tmp_path / "initial-options.json"
        harness_path = tmp_path / "dom-harness.js"
        script_path.write_text(script, encoding="utf-8")
        options_path.write_text(json.dumps(initial_options), encoding="utf-8")
        harness_path.write_text(harness, encoding="utf-8")
        completed = subprocess.run(
            [node, str(harness_path), str(script_path), str(options_path)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.strip() == "OK"
    finally:
        store.close()


def test_sample_gap_events_use_actual_intervals(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=0.0, ended=100.0)
        store.insert([_row(mount_id, value) for value in (10.0, 30.0, 60.0)])
        result = write_monitor_report(
            store,
            _request(start=0.0, end=100.0, accepted_at=2000.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        html = open(result.html_path, encoding="utf-8").read()
        assert "1970-01-01T00:00:10Z 至 1970-01-01T00:00:30Z" in html
        assert "1970-01-01T00:00:30Z 至 1970-01-01T00:01:00Z" in html
    finally:
        store.close()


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
        assert "请求时间" in html and "<dt>挂载</dt><dd>1</dd>" in html
        assert "原始采样 <strong>1</strong>" in html
        assert "精确归属（已纳入趋势）" in html
        markdown = Path(result.path).read_text(encoding="utf-8")
        assert "主要 IP" in markdown and "采样空档" in markdown and "计数器空档" in markdown
        assert "| DUT 网关成功率 | 100% |" in markdown
        assert "<dt>DUT 网关</dt><dd><strong>100%</strong>" in html
        payload = json.loads(re.search(r"const reportData = (\{.*?\});", html).group(1))
        assert payload["dutSelections"][0]["readouts"] == list(result.readouts)
    finally:
        store.close()


def test_report_stylesheet_contains_only_css(tmp_path):
    with closing(MonitorStore(tmp_path / "monitor.sqlite")) as store:
        result = write_monitor_report(
            store, _request(), tmp_path / "reports", cancelled=lambda: False
        )
        html = Path(result.html_path).read_text(encoding="utf-8")
        style = html.split("<style>", 1)[1].split("</style>", 1)[0]
        assert "# noqa" not in style and "@media print" in style


def test_official_reports_are_not_visible_during_generation(tmp_path, monkeypatch):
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

        monkeypatch.setattr(monitor_report, "_build_report", blocked_build)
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
