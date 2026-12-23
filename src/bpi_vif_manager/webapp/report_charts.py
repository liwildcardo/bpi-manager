"""Monitoring trend aggregation and dependency-free SVG charts."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape
from statistics import median
from typing import Any, Literal

from bpi_vif_manager.webapp.report_model import normalize_mac


@dataclass(frozen=True)
class TrendPoint:
    x: float
    y: float | None
    first_observed: float | None = None
    last_observed: float | None = None


@dataclass(frozen=True)
class TrendSeries:
    key: str
    label: str
    unit: str
    color: str
    points: tuple[TrendPoint, ...]
    axis: Literal["left", "right"] = "left"
    dashed: bool = False
    gap_limit_s: float | None = None
    bucket_s: float | None = None


@dataclass(frozen=True)
class ChartEvent:
    at: float
    kind: str
    text: str
    device_id: str | None = None
    mount_id: str | None = None


@dataclass(frozen=True)
class TrendCharts:
    success_rate: tuple[TrendSeries, ...]
    probe: tuple[TrendSeries, ...]
    throughput: tuple[TrendSeries, ...]
    events: tuple[ChartEvent, ...]


@dataclass(frozen=True)
class TrendSelection:
    key: str
    label: str
    device_id: str | None
    mount_id: str | None
    charts: TrendCharts
    readouts: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class TrendReportData:
    dut_selections: tuple[TrendSelection, ...]
    client_selections: tuple[TrendSelection, ...]
    events: tuple[ChartEvent, ...]
    window_start: float = 0.0
    window_end: float = 0.0


@dataclass
class _BucketStats:
    dut_success: int = 0
    dut_valid: int = 0
    dut_rtt_total: float = 0.0
    dut_rtt_count: int = 0
    dut_loss_total: float = 0.0
    dut_loss_count: int = 0
    wan_success: int = 0
    wan_valid: int = 0
    wan_rtt_total: float = 0.0
    wan_rtt_count: int = 0
    wan_loss_total: float = 0.0
    wan_loss_count: int = 0
    dns_success: int = 0
    dns_valid: int = 0
    http_success: int = 0
    http_valid: int = 0
    rx_total: float = 0.0
    rx_count: int = 0
    tx_total: float = 0.0
    tx_count: int = 0
    observed: dict[str, list[float]] = field(default_factory=dict)

    def _observe(self, key: str, observed_at: float) -> None:
        self.observed.setdefault(key, []).append(observed_at)

    def add(self, row: Mapping[str, Any], observed_at: float) -> None:
        self._add_probe(
            row.get("ping_dut_loss"),
            row.get("ping_dut_rtt"),
            "dut",
            observed_at,
        )
        self._add_probe(
            row.get("ping_wan_loss"),
            row.get("ping_wan_rtt"),
            "wan",
            observed_at,
        )
        dns_ok = row.get("dns_ok")
        if dns_ok is not None:
            self.dns_valid += 1
            self.dns_success += 1 if bool(dns_ok) else 0
            self._observe("dns_success", observed_at)
        http_code = _float_or_none(row.get("http_code"))
        http_ms = _float_or_none(row.get("http_ms"))
        if http_code is not None or http_ms is not None:
            self.http_valid += 1
            self._observe("http_success", observed_at)
        if http_code is not None and http_code > 0:
            self.http_success += 1
        rx_bps = _float_or_none(row.get("rx_bps"))
        tx_bps = _float_or_none(row.get("tx_bps"))
        if rx_bps is not None:
            self.rx_total += rx_bps * 8 / 1_000_000
            self.rx_count += 1
            self._observe("rx_mbps", observed_at)
        if tx_bps is not None:
            self.tx_total += tx_bps * 8 / 1_000_000
            self.tx_count += 1
            self._observe("tx_mbps", observed_at)

    def _add_probe(self, loss_value: Any, rtt_value: Any, prefix: str, observed_at: float) -> None:
        loss = _float_or_none(loss_value)
        rtt = _float_or_none(rtt_value)
        if loss is not None and not 0 <= loss <= 1:
            loss = None
        if loss is None and rtt is None:
            return
        valid = getattr(self, f"{prefix}_valid")
        setattr(self, f"{prefix}_valid", valid + 1)
        self._observe(f"{prefix}_success", observed_at)
        successful = (loss is not None and loss < 1) or (loss is None and rtt is not None)
        if successful:
            success = getattr(self, f"{prefix}_success")
            setattr(self, f"{prefix}_success", success + 1)
            if rtt is not None:
                total = getattr(self, f"{prefix}_rtt_total")
                count = getattr(self, f"{prefix}_rtt_count")
                setattr(self, f"{prefix}_rtt_total", total + rtt)
                setattr(self, f"{prefix}_rtt_count", count + 1)
                self._observe(f"{prefix}_rtt", observed_at)
        if loss is not None:
            loss_total = getattr(self, f"{prefix}_loss_total")
            loss_count = getattr(self, f"{prefix}_loss_count")
            setattr(self, f"{prefix}_loss_total", loss_total + loss * 100)
            setattr(self, f"{prefix}_loss_count", loss_count + 1)
            self._observe(f"{prefix}_loss", observed_at)


@dataclass(frozen=True)
class _AttributedRow:
    row: Mapping[str, Any]
    mount: Mapping[str, Any]
    observed_at: float


def _float_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


def _bucket_size(window_start: float, window_end: float) -> float:
    length = window_end - window_start
    if length <= 2 * 3600:
        return 60.0
    if length <= 24 * 3600:
        return 300.0
    if length <= 7 * 86400:
        return 3600.0
    return 86400.0


def _bucket_starts(window_start: float, window_end: float, bucket_s: float) -> list[float]:
    first = (window_start // bucket_s) * bucket_s
    result = []
    current = first
    while current < window_end:
        result.append(current)
        current += bucket_s
    return result


def _rate(success: int, valid: int) -> float | None:
    return success / valid * 100 if valid else None


def _average(total: float, count: int) -> float | None:
    return total / count if count else None


def _attributed_rows(
    rows: Sequence[Mapping[str, Any]],
    mounts: Sequence[Mapping[str, Any]],
    window_start: float,
    window_end: float,
) -> list[_AttributedRow]:
    mounts_by_id = {str(mount["mount_id"]): mount for mount in mounts}
    attributed = []
    for row in rows:
        mount_id = str(row.get("report_mount_id") or "")
        observed_at = _float_or_none(row.get("report_observed_at"))
        mount = mounts_by_id.get(mount_id)
        if mount is None or observed_at is None:
            continue
        if not window_start <= observed_at < window_end:
            continue
        started_at = _float_or_none(mount.get("started_at"))
        ended_at = _float_or_none(mount.get("ended_at"))
        if started_at is not None and observed_at < started_at:
            continue
        if ended_at is not None and observed_at >= ended_at:
            continue
        if str(row.get("device_id") or "") != str(mount.get("device_id") or ""):
            continue
        if str(row.get("client_type") or "") != str(mount.get("client_type") or ""):
            continue
        if str(row.get("index") or "") != str(mount.get("index") or ""):
            continue
        if normalize_mac(row.get("mac")) != normalize_mac(mount.get("mac")):
            continue
        attributed.append(_AttributedRow(row, mount, observed_at))
    return sorted(attributed, key=lambda item: item.observed_at)


def _disconnect_events(
    rows: Sequence[_AttributedRow], expected_interval_s: float
) -> tuple[ChartEvent, ...]:
    events: list[ChartEvent] = []
    last_by_mount: dict[str, float] = {}
    for item in rows:
        if str(item.row.get("state") or "").lower() != "disconnect":
            continue
        mount_id = str(item.mount["mount_id"])
        previous = last_by_mount.get(mount_id)
        if previous is not None and item.observed_at - previous <= 2 * expected_interval_s:
            last_by_mount[mount_id] = item.observed_at
            continue
        events.append(
            ChartEvent(
                item.observed_at,
                "disconnect",
                "关联断开",
                str(item.mount.get("device_id") or ""),
                str(item.mount.get("mount_id") or ""),
            )
        )
        last_by_mount[mount_id] = item.observed_at
    return tuple(events)


def _build_charts(
    rows: Sequence[_AttributedRow],
    *,
    window_start: float,
    window_end: float,
    expected_interval_s: float,
) -> TrendCharts:
    bucket_s = _bucket_size(window_start, window_end)
    starts = [
        max(start, window_start) for start in _bucket_starts(window_start, window_end, bucket_s)
    ]
    aggregates = {start: _BucketStats() for start in starts}
    for item in rows:
        bucket = max((item.observed_at // bucket_s) * bucket_s, window_start)
        if bucket in aggregates:
            aggregates[bucket].add(item.row, item.observed_at)

    def series(
        key: str,
        label: str,
        unit: str,
        color: str,
        value: Callable[[_BucketStats], float | None],
        *,
        axis: Literal["left", "right"] = "left",
        dashed: bool = False,
    ) -> TrendSeries:
        points = []
        for start in starts:
            stats = aggregates[start]
            observed = stats.observed.get(key, [])
            points.append(
                TrendPoint(
                    start,
                    value(stats),
                    min(observed) if observed else None,
                    max(observed) if observed else None,
                )
            )
        return TrendSeries(
            key,
            label,
            unit,
            color,
            tuple(points),
            axis,
            dashed,
            max(2 * expected_interval_s, bucket_s),
            bucket_s,
        )

    return TrendCharts(
        success_rate=(
            series(
                "dut_success",
                "DUT 网关成功率",
                "%",
                "#a45f00",
                lambda s: _rate(s.dut_success, s.dut_valid),
            ),
            series(
                "wan_success",
                "WAN 公网成功率",
                "%",
                "#167a96",
                lambda s: _rate(s.wan_success, s.wan_valid),
            ),
            series(
                "dns_success",
                "DNS 成功率",
                "%",
                "#167d52",
                lambda s: _rate(s.dns_success, s.dns_valid),
                dashed=True,
            ),
            series(
                "http_success",
                "HTTP 可达率",
                "%",
                "#5b3fb5",
                lambda s: _rate(s.http_success, s.http_valid),
                dashed=True,
            ),
        ),
        probe=(
            series(
                "dut_rtt",
                "DUT RTT",
                "ms",
                "#a45f00",
                lambda s: _average(s.dut_rtt_total, s.dut_rtt_count),
            ),
            series(
                "wan_rtt",
                "WAN RTT",
                "ms",
                "#167a96",
                lambda s: _average(s.wan_rtt_total, s.wan_rtt_count),
            ),
            series(
                "dut_loss",
                "DUT 丢包率",
                "%",
                "#c43d3d",
                lambda s: _average(s.dut_loss_total, s.dut_loss_count),
                axis="right",
                dashed=True,
            ),
            series(
                "wan_loss",
                "WAN 丢包率",
                "%",
                "#5b3fb5",
                lambda s: _average(s.wan_loss_total, s.wan_loss_count),
                axis="right",
                dashed=True,
            ),
        ),
        throughput=(
            series(
                "rx_mbps", "接收速率", "Mbps", "#167d52", lambda s: _average(s.rx_total, s.rx_count)
            ),
            series(
                "tx_mbps", "发送速率", "Mbps", "#167a96", lambda s: _average(s.tx_total, s.tx_count)
            ),
        ),
        events=_disconnect_events(rows, expected_interval_s),
    )


def _format_value(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:.2f}".rstrip("0").rstrip(".") + suffix


def _readouts_for_rows(rows: Sequence[_AttributedRow]) -> tuple[dict[str, str], ...]:
    sample_count = len(rows)
    online_samples = sum(
        str(item.row.get("state") or "").strip().lower() == "online"
        and bool(str(item.row.get("ip") or "").strip())
        for item in rows
    )

    def rate(success: int, valid: int) -> float | None:
        return success / valid * 100 if valid else None

    def probe(prefix: str) -> tuple[int, int, float, int, float, int]:
        success = 0
        valid = 0
        rtt_total = 0.0
        rtt_count = 0
        loss_total = 0.0
        loss_count = 0
        for item in rows:
            loss = _float_or_none(item.row.get(f"ping_{prefix}_loss"))
            rtt = _float_or_none(item.row.get(f"ping_{prefix}_rtt"))
            if loss is not None and not 0 <= loss <= 1:
                loss = None
            if loss is None and rtt is None:
                continue
            valid += 1
            if (loss is not None and loss < 1) or (loss is None and rtt is not None):
                success += 1
                if rtt is not None:
                    rtt_total += rtt
                    rtt_count += 1
            if loss is not None:
                loss_total += loss * 100
                loss_count += 1
        return success, valid, rtt_total, rtt_count, loss_total, loss_count

    dut_success, dut_valid, dut_rtt, dut_rtt_count, dut_loss, dut_loss_count = probe("dut")
    wan_success, wan_valid, wan_rtt, wan_rtt_count, wan_loss, wan_loss_count = probe("wan")
    dns_rows = [item for item in rows if item.row.get("dns_ok") is not None]
    http_rows = [
        item
        for item in rows
        if item.row.get("http_code") is not None or item.row.get("http_ms") is not None
    ]
    rx_values = [_float_or_none(item.row.get("rx_bps")) for item in rows]
    tx_values = [_float_or_none(item.row.get("tx_bps")) for item in rows]
    rx_mbps = [value * 8 / 1_000_000 for value in rx_values if value is not None]
    tx_mbps = [value * 8 / 1_000_000 for value in tx_values if value is not None]
    return (
        {
            "label": "关联/DHCP 在线比例",
            "value": _format_value(rate(online_samples, sample_count), "%"),
        },
        {"label": "DUT 网关成功率", "value": _format_value(rate(dut_success, dut_valid), "%")},
        {"label": "WAN 公网成功率", "value": _format_value(rate(wan_success, wan_valid), "%")},
        {
            "label": "DNS 成功率",
            "value": _format_value(
                rate(sum(bool(item.row.get("dns_ok")) for item in dns_rows), len(dns_rows)), "%"
            ),
        },
        {
            "label": "HTTP 可达率",
            "value": _format_value(
                rate(
                    sum((_float_or_none(item.row.get("http_code")) or 0) > 0 for item in http_rows),
                    len(http_rows),
                ),
                "%",
            ),
        },
        {"label": "DUT 平均 RTT", "value": _format_value(_average(dut_rtt, dut_rtt_count), " ms")},
        {"label": "WAN 平均 RTT", "value": _format_value(_average(wan_rtt, wan_rtt_count), " ms")},
        {
            "label": "DUT 平均丢包率",
            "value": _format_value(_average(dut_loss, dut_loss_count), "%"),
        },
        {
            "label": "WAN 平均丢包率",
            "value": _format_value(_average(wan_loss, wan_loss_count), "%"),
        },
        {
            "label": "接收平均速率",
            "value": _format_value(_average(sum(rx_mbps), len(rx_mbps)), " Mbps"),
        },
        {
            "label": "发送平均速率",
            "value": _format_value(_average(sum(tx_mbps), len(tx_mbps)), " Mbps"),
        },
    )


def build_trend_report(
    rows: Sequence[Mapping[str, Any]],
    mounts: Sequence[Mapping[str, Any]],
    *,
    window_start: float,
    window_end: float,
    expected_interval_s: float,
    device_ids: Sequence[str] | None = None,
    device_names: Mapping[str, str] | None = None,
) -> TrendReportData:
    attributed = _attributed_rows(rows, mounts, window_start, window_end)
    sorted_mounts = sorted(
        mounts,
        key=lambda mount: (
            str(mount.get("device_name") or mount.get("device_id") or ""),
            str(mount.get("client_type") or ""),
            int(mount.get("index") or 0),
            float(mount.get("started_at") or 0),
            str(mount.get("mount_id") or ""),
        ),
    )
    dut_ids = (
        list(device_ids)
        if device_ids is not None
        else sorted({str(mount.get("device_id") or "") for mount in sorted_mounts})
    )
    dut_selections = [
        TrendSelection(
            "all",
            "全部 DUT",
            None,
            None,
            _build_charts(
                attributed,
                window_start=window_start,
                window_end=window_end,
                expected_interval_s=expected_interval_s,
            ),
            _readouts_for_rows(attributed),
        )
    ]
    for device_id in dut_ids:
        device_mounts = [
            mount for mount in sorted_mounts if str(mount.get("device_id") or "") == device_id
        ]
        device_rows = [
            item for item in attributed if str(item.mount.get("device_id") or "") == device_id
        ]
        device_name = (
            str(device_names.get(device_id) or device_mounts[0].get("device_name") or device_id)
            if device_names and device_mounts
            else str(device_names.get(device_id) or device_id)
            if device_names
            else str(device_mounts[0].get("device_name") or device_id)
            if device_mounts
            else device_id
        )
        dut_selections.append(
            TrendSelection(
                device_id,
                device_name,
                device_id,
                None,
                _build_charts(
                    device_rows,
                    window_start=window_start,
                    window_end=window_end,
                    expected_interval_s=expected_interval_s,
                ),
                _readouts_for_rows(device_rows),
            )
        )
    client_selections = [
        TrendSelection(
            "all",
            "全部客户端",
            None,
            None,
            _build_charts(
                attributed,
                window_start=window_start,
                window_end=window_end,
                expected_interval_s=expected_interval_s,
            ),
            _readouts_for_rows(attributed),
        )
    ]
    for mount in sorted_mounts:
        mount_id = str(mount["mount_id"])
        mount_rows = [item for item in attributed if str(item.mount["mount_id"]) == mount_id]
        device_id = str(mount.get("device_id") or "")
        device_name = str(mount.get("device_name") or device_id)
        started_at = float(mount.get("started_at") or 0)
        ended_at = _float_or_none(mount.get("ended_at"))
        started_text = datetime.fromtimestamp(started_at, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        ended_text = (
            datetime.fromtimestamp(ended_at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if ended_at is not None
            else "进行中"
        )
        label = (
            f"{device_name} {mount.get('client_type')} #{mount.get('index')} {mount.get('mac')} "
            f"（{started_text} 至 {ended_text}）"
        )
        client_selections.append(
            TrendSelection(
                mount_id,
                label,
                device_id,
                mount_id,
                _build_charts(
                    mount_rows,
                    window_start=window_start,
                    window_end=window_end,
                    expected_interval_s=expected_interval_s,
                ),
                _readouts_for_rows(mount_rows),
            )
        )
    return TrendReportData(
        tuple(dut_selections),
        tuple(client_selections),
        _disconnect_events(attributed, expected_interval_s),
        window_start,
        window_end,
    )


def _domain(
    values: Sequence[float], minimum: float | None, maximum: float | None
) -> tuple[float, float]:
    low = minimum if minimum is not None else (min(values) if values else 0.0)
    high = maximum if maximum is not None else (max(values) if values else 1.0)
    if high <= low:
        high = low + 1.0
    return float(low), float(high)


def _segments(
    points: Sequence[TrendPoint], gap_limit_s: float | None = None
) -> list[list[TrendPoint]]:
    positive_deltas = [
        points[index].x - points[index - 1].x
        for index in range(1, len(points))
        if points[index].x > points[index - 1].x
    ]
    gap_limit = (
        gap_limit_s
        if gap_limit_s is not None
        else median(positive_deltas) * 2.5
        if positive_deltas
        else None
    )
    segments: list[list[TrendPoint]] = []
    current: list[TrendPoint] = []
    for point in points:
        if point.y is None:
            if current:
                segments.append(current)
                current = []
            continue
        if current:
            previous = current[-1]
            if previous.last_observed is not None and point.first_observed is not None:
                actual_gap = point.first_observed - previous.last_observed
                if gap_limit_s is not None and actual_gap > gap_limit_s:
                    segments.append(current)
                    current = []
            elif gap_limit is not None and point.x - previous.x > gap_limit:
                segments.append(current)
                current = []
        current.append(point)
    if current:
        segments.append(current)
    return segments


def render_line_chart_svg(
    title: str,
    series: Sequence[TrendSeries],
    *,
    y_min: float | None = None,
    y_max: float | None = None,
    right_min: float | None = None,
    right_max: float | None = None,
    events: Sequence[ChartEvent] = (),
    window_start: float | None = None,
    window_end: float | None = None,
) -> str:
    width = 900.0
    height = 230.0
    left = 55.0
    right = 835.0
    top = 52.0
    bottom = 190.0
    x_values = [point.x for item in series for point in item.points if point.y is not None]
    x_values.extend(event.at for event in events)
    if not x_values:
        x_values = [point.x for item in series for point in item.points]
    x_min, x_max = _domain(x_values, None, None)
    if window_start is not None and window_end is not None and window_end > window_start:
        x_min, x_max = window_start, window_end
    if window_start is None and x_values and len(set(x_values)) == 1:
        x_min, x_max = x_min - 0.5, x_max + 0.5
    left_values = [
        point.y
        for item in series
        if item.axis == "left"
        for point in item.points
        if point.y is not None
    ]
    right_values = [
        point.y
        for item in series
        if item.axis == "right"
        for point in item.points
        if point.y is not None
    ]
    has_right = bool(right_values) or any(item.axis == "right" for item in series)
    left_min, left_max = _domain(left_values, y_min, y_max)
    right_low, right_high = _domain(right_values, right_min, right_max)

    def x_of(value: float) -> float:
        return left + (value - x_min) / (x_max - x_min) * (right - left)

    def y_of(value: float, axis: str) -> float:
        low, high = (left_min, left_max) if axis == "left" else (right_low, right_high)
        return bottom - (value - low) / (high - low) * (bottom - top)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(width)} {int(height)}" role="img" aria-label="{escape(title, quote=True)}">',  # noqa: E501
        f"<title>{escape(title)}</title>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{left:.1f}" y="22" font-size="15" font-weight="700" fill="#14262a">{escape(title)}</text>',  # noqa: E501
    ]
    legend_x = left
    for item in series:
        dash = ' stroke-dasharray="5 3"' if item.dashed else ""
        parts.append(
            f'<line x1="{legend_x:.1f}" y1="37" x2="{legend_x + 22:.1f}" y2="37" stroke="{escape(item.color, quote=True)}" stroke-width="2"{dash}/>'  # noqa: E501
        )
        label = f"{item.label} ({item.unit})"
        parts.append(
            f'<text x="{legend_x + 28:.1f}" y="41" font-size="10" fill="#425b61">{escape(label)}</text>'  # noqa: E501
        )
        legend_x += max(125.0, len(label) * 7.0)
    for tick in range(5):
        ratio = tick / 4
        y = top + ratio * (bottom - top)
        value = left_max - ratio * (left_max - left_min)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#e2eaec"/>')
        parts.append(
            f'<text x="{left - 8:.1f}" y="{y + 3:.1f}" text-anchor="end" font-size="10" fill="#5e7479">{value:.1f}</text>'  # noqa: E501
        )
        if has_right:
            right_value = right_high - ratio * (right_high - right_low)
            parts.append(
                f'<text x="{right + 8:.1f}" y="{y + 3:.1f}" font-size="10" fill="#5e7479">{right_value:.1f}</text>'  # noqa: E501
            )
    for item in series:
        for segment in _segments(item.points, item.gap_limit_s):
            pixels = [(x_of(point.x), y_of(float(point.y), item.axis)) for point in segment]
            dash = ' stroke-dasharray="5 3"' if item.dashed else ""
            if len(pixels) == 1:
                x, y = pixels[0]
                parts.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.5" fill="{escape(item.color, quote=True)}"/>'  # noqa: E501
                )
            else:
                path = " ".join(
                    f"{'M' if index == 0 else 'L'}{x:.1f},{y:.1f}"
                    for index, (x, y) in enumerate(pixels)
                )
                parts.append(
                    f'<path d="{path}" fill="none" stroke="{escape(item.color, quote=True)}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"{dash}/>'  # noqa: E501
                )
    for index, event in enumerate(events):
        x = x_of(event.at)
        timestamp = datetime.fromtimestamp(event.at, timezone.utc).strftime("%H:%M:%S")
        label_y = top + 14 + min(index, 4) * 14
        anchor = "end" if x > (left + right) / 2 else "start"
        label_x = x - 4 if anchor == "end" else x + 4
        parts.append(
            f'<line x1="{x:.1f}" y1="{top:.1f}" x2="{x:.1f}" y2="{bottom:.1f}" stroke="#c43d3d" stroke-dasharray="4 3"/>'  # noqa: E501
        )
        if index < 4:
            parts.append(
                f'<text x="{label_x:.1f}" y="{label_y:.1f}" text-anchor="{anchor}" font-size="10" fill="#c43d3d">{escape(timestamp)} {escape(event.text)}</text>'  # noqa: E501
            )
        elif index == 4:
            remaining = len(events) - 4
            parts.append(
                f'<text x="{label_x:.1f}" y="{label_y:.1f}" text-anchor="{anchor}" font-size="10" fill="#c43d3d">另有 {remaining} 个事件</text>'  # noqa: E501
            )
    for tick in range(4):
        x_value = x_min + tick / 3 * (x_max - x_min)
        x = x_of(x_value)
        timestamp = datetime.fromtimestamp(x_value, timezone.utc).strftime("%m-%d %H:%M")
        parts.append(
            f'<text x="{x:.1f}" y="{bottom + 22:.1f}" text-anchor="middle" font-size="10" fill="#5e7479">{timestamp}</text>'  # noqa: E501
        )
    parts.append("</svg>")
    return "".join(parts)
