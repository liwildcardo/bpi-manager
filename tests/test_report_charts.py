from __future__ import annotations

from bpi_vif_manager.webapp.report_charts import (
    ChartEvent,
    TrendAccumulator,
    TrendPoint,
    TrendSeries,
    _segments,
    build_trend_report,
    render_line_chart_svg,
)


def _mount(
    mount_id: str,
    *,
    index: int,
    mac: str,
    started_at: float,
    ended_at: float,
    source: str = "created",
) -> dict:
    return {
        "mount_id": mount_id,
        "device_id": "A",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": index,
        "mac": mac,
        "started_at": started_at,
        "ended_at": ended_at,
        "start_source": source,
    }


def _row(
    mount_id: str | None,
    observed_at: float,
    *,
    mac: str = "02:00:00:00:00:01",
    index: int = 0,
    state: str = "online",
    legacy: bool = False,
) -> dict:
    return {
        "ts": observed_at,
        "report_observed_at": None if legacy else observed_at,
        "report_mount_id": mount_id,
        "device_id": "A",
        "device_name": "设备A",
        "client_type": "wireless",
        "index": index,
        "mac": mac,
        "state": state,
        "ip": "198.51.100.2" if state == "online" else "",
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
    }


def test_all_exact_mounts_are_selectable_and_legacy_stays_evidence_only():
    mounts = [
        _mount("mount-old", index=0, mac="02:00:00:00:00:01", started_at=0.0, ended_at=100.0),
        _mount(
            "mount-new",
            index=0,
            mac="02:00:00:00:00:02",
            started_at=100.0,
            ended_at=200.0,
            source="discovered",
        ),
        _mount("mount-other", index=1, mac="02:00:00:00:00:03", started_at=100.0, ended_at=200.0),
    ]
    rows = [
        _row("mount-old", 20.0),
        _row("mount-old", 40.0),
        _row("mount-new", 120.0, mac="02:00:00:00:00:02"),
        _row("mount-new", 140.0, mac="02:00:00:00:00:02"),
        _row("mount-other", 120.0, mac="02:00:00:00:00:03", index=1),
        _row(None, 50.0, legacy=True),
        _row(None, 60.0, legacy=False),
    ]
    data = build_trend_report(
        rows,
        mounts,
        window_start=0.0,
        window_end=200.0,
        expected_interval_s=5.0,
    )
    client_keys = [selection.key for selection in data.client_selections]
    assert client_keys == ["all", "mount-old", "mount-new", "mount-other"]
    assert [selection.mount_id for selection in data.client_selections[1:]] == [
        "mount-old",
        "mount-new",
        "mount-other",
    ]
    assert [selection.key for selection in data.dut_selections] == ["all", "A"]


def test_svg_charts_preserve_gaps_units_and_single_points():
    series = [
        TrendSeries(
            "rtt",
            "RTT",
            "ms",
            "#167a96",
            (
                TrendPoint(0.0, 10.0),
                TrendPoint(5.0, 0.0),
                TrendPoint(10.0, None),
                TrendPoint(20.0, 12.0),
            ),
        ),
        TrendSeries(
            "loss",
            "丢包率",
            "%",
            "#c43d3d",
            (
                TrendPoint(0.0, 0.0),
                TrendPoint(5.0, 1.0),
                TrendPoint(10.0, None),
                TrendPoint(20.0, 2.0),
            ),
            axis="right",
            dashed=True,
        ),
    ]
    svg = render_line_chart_svg("RTT / 丢包率", series, right_min=0.0, right_max=100.0)
    assert "<svg" in svg and "</svg>" in svg
    assert "ms" in svg and "%" in svg
    assert "stroke-dasharray" in svg
    assert "<circle" in svg
    assert svg.count("<path") >= 2


def test_success_rate_probe_and_throughput_series_use_expected_units():
    mount = _mount("mount-1", index=0, mac="02:00:00:00:00:01", started_at=0.0, ended_at=100.0)
    rows = [
        dict(_row("mount-1", 70.0), rx_bps=0.0, tx_bps=0.0),
        _row("mount-1", 15.0),
    ]
    data = build_trend_report(
        rows,
        [mount],
        window_start=0.0,
        window_end=100.0,
        expected_interval_s=5.0,
    )
    charts = data.client_selections[0].charts
    assert {series.unit for series in charts.success_rate} == {"%"}
    assert {series.unit for series in charts.throughput} == {"Mbps"}
    assert {series.unit for series in charts.probe} == {"ms", "%"}
    assert any(point.y == 0.0 for series in charts.throughput for point in series.points)


def test_disconnect_event_is_rendered_on_svg_without_verdict_words():
    mount = _mount("mount-1", index=0, mac="02:00:00:00:00:01", started_at=0.0, ended_at=100.0)
    rows = [_row("mount-1", 10.0), _row("mount-1", 20.0, state="disconnect")]
    data = build_trend_report(
        rows,
        [mount],
        window_start=0.0,
        window_end=100.0,
        expected_interval_s=5.0,
    )
    assert data.events and data.events[0].text == "关联断开"
    svg = render_line_chart_svg(
        "连接成功率",
        data.client_selections[0].charts.success_rate,
        events=data.events,
    )
    assert "关联断开" in svg
    for word in ("失败", "通过", "待确认", "PASS", "FAIL"):
        assert word not in svg


def test_single_data_bucket_is_centered_and_event_labels_are_staggered():
    series = [
        TrendSeries(
            "dut_success",
            "DUT 网关成功率",
            "%",
            "#a45f00",
            (TrendPoint(0.0, None), TrendPoint(100.0, 100.0)),
        )
    ]
    events = [
        ChartEvent(100.0, "disconnect", "关联断开"),
        ChartEvent(100.0, "disconnect", "关联断开"),
    ]
    svg = render_line_chart_svg("连接成功率", series, events=events)
    assert "<circle" in svg
    assert svg.count("关联断开") == 2
    assert svg.count('y="66.0"') == 1 and svg.count('y="80.0"') == 1
    assert 'text-anchor="end"' in svg


def test_long_range_x_axis_includes_dates():
    series = [
        TrendSeries(
            "dut_success",
            "DUT 网关成功率",
            "%",
            "#a45f00",
            (TrendPoint(0.0, 100.0), TrendPoint(172800.0, 99.0)),
        )
    ]
    svg = render_line_chart_svg("连接成功率", series)
    assert "01-02" in svg
    assert "01-01" in svg


def test_gap_inside_bucket_breaks_both_connectors():
    mount = _mount(
        "mount-1", index=0, mac="02:00:00:00:00:01", started_at=0.0, ended_at=180.0
    )

    def success_series(observed_times):
        data = build_trend_report(
            [_row("mount-1", value) for value in observed_times],
            [mount],
            window_start=0.0,
            window_end=180.0,
            expected_interval_s=5.0,
        )
        return data.client_selections[1].charts.success_rate[0]

    gapped = success_series((50.0, 55.0, 60.0, 110.0, 115.0, 120.0, 125.0))

    assert [point.x for point in gapped.points if point.y is not None] == [0.0, 60.0, 120.0]
    assert [len(segment) for segment in _segments(gapped.points, gapped.gap_limit_s)] == [
        1,
        1,
        1,
    ]
    middle = [point for point in gapped.points if point.y is not None][1]
    assert middle.gap_inside_bucket is True
    svg = render_line_chart_svg("连接成功率", [gapped])
    assert svg.count("<path") == 0
    assert svg.count("<circle") == 3

    continuous = success_series((50.0, 55.0, 60.0, 70.0, 80.0, 90.0, 100.0, 110.0, 120.0))
    assert [len(segment) for segment in _segments(continuous.points, continuous.gap_limit_s)] == [
        3
    ]


def test_add_sample_keeps_mount_device_fallback_without_row_device_id():
    mount = _mount(
        "mount-1", index=0, mac="02:00:00:00:00:01", started_at=0.0, ended_at=100.0
    )
    row = _row("mount-1", 10.0)
    row.pop("device_id")
    accumulator = TrendAccumulator(0.0, 100.0, 5.0)

    accumulator.add_sample("mount-1", row, 10.0)
    data = accumulator.build([mount], device_ids=["A"])

    client_series = data.client_selections[1].charts.success_rate[0]
    dut_series = next(
        selection for selection in data.dut_selections if selection.key == "A"
    ).charts.success_rate[0]
    assert [point.y for point in client_series.points if point.y is not None] == [100.0]
    assert [point.y for point in dut_series.points if point.y is not None] == [100.0]
