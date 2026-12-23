"""Monitoring trend aggregation and dependency-free SVG charts."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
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
    gap_inside_bucket: bool = False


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


@dataclass(slots=True)
class _MetricObservation:
    first: float
    last: float
    previous: float | None = None
    gap_inside_bucket: bool = False


@dataclass(frozen=True, slots=True)
class _ProbeSample:
    loss: float | None
    rtt: float | None
    success: bool


@dataclass(frozen=True, slots=True)
class _Sample:
    state: str
    online: bool
    dut: _ProbeSample
    wan: _ProbeSample
    dns_ok: bool | None
    http_code: float | None
    http_ms: float | None
    rx_mbps: float | None
    tx_mbps: float | None
    valid_metrics: frozenset[str]


@dataclass(slots=True)
class _BucketStats:
    samples: int = 0
    online: int = 0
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
    observed: dict[str, _MetricObservation] = field(default_factory=dict)

    def merge(self, other: _BucketStats) -> None:
        for name in _BUCKET_COUNTERS:
            setattr(self, name, getattr(self, name) + getattr(other, name))
        # This merge only supplies aggregate readouts. Chart continuity is
        # accumulated from actual observations for each scope, never inferred
        # by combining per-mount gap flags.
        for key, observation in other.observed.items():
            current = self.observed.get(key)
            if current is None:
                self.observed[key] = _MetricObservation(observation.first, observation.last)
            else:
                current.first = min(current.first, observation.first)
                current.last = max(current.last, observation.last)

    def add(self, sample: _Sample) -> None:
        self.samples += 1
        if sample.online:
            self.online += 1
        self._add_probe(sample.dut, "dut", sample.valid_metrics)
        self._add_probe(sample.wan, "wan", sample.valid_metrics)
        if "dns_success" in sample.valid_metrics:
            self.dns_valid += 1
            self.dns_success += 1 if bool(sample.dns_ok) else 0
        if "http_success" in sample.valid_metrics:
            self.http_valid += 1
        if sample.http_code is not None and sample.http_code > 0:
            self.http_success += 1
        if "rx_mbps" in sample.valid_metrics and sample.rx_mbps is not None:
            self.rx_total += sample.rx_mbps
            self.rx_count += 1
        if "tx_mbps" in sample.valid_metrics and sample.tx_mbps is not None:
            self.tx_total += sample.tx_mbps
            self.tx_count += 1

    def _add_probe(
        self, probe: _ProbeSample, prefix: str, valid_metrics: frozenset[str]
    ) -> None:
        if f"{prefix}_success" in valid_metrics:
            valid = getattr(self, f"{prefix}_valid")
            setattr(self, f"{prefix}_valid", valid + 1)
            if probe.success:
                success = getattr(self, f"{prefix}_success")
                setattr(self, f"{prefix}_success", success + 1)
        if f"{prefix}_rtt" in valid_metrics and probe.rtt is not None:
            total = getattr(self, f"{prefix}_rtt_total")
            count = getattr(self, f"{prefix}_rtt_count")
            setattr(self, f"{prefix}_rtt_total", total + probe.rtt)
            setattr(self, f"{prefix}_rtt_count", count + 1)
        if f"{prefix}_loss" in valid_metrics and probe.loss is not None:
            loss_total = getattr(self, f"{prefix}_loss_total")
            loss_count = getattr(self, f"{prefix}_loss_count")
            setattr(self, f"{prefix}_loss_total", loss_total + probe.loss * 100)
            setattr(self, f"{prefix}_loss_count", loss_count + 1)


_BUCKET_COUNTERS = tuple(item.name for item in fields(_BucketStats) if item.name != "observed")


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


def _probe_sample(
    loss_value: Any, rtt_value: Any, prefix: str, valid_metrics: set[str]
) -> _ProbeSample:
    loss = _float_or_none(loss_value)
    rtt = _float_or_none(rtt_value)
    if loss is not None and not 0 <= loss <= 1:
        loss = None
    valid = loss is not None or rtt is not None
    successful = (loss is not None and loss < 1) or (loss is None and rtt is not None)
    if valid:
        valid_metrics.add(f"{prefix}_success")
    if successful and rtt is not None:
        valid_metrics.add(f"{prefix}_rtt")
    if loss is not None:
        valid_metrics.add(f"{prefix}_loss")
    return _ProbeSample(loss, rtt, successful)


def _sample_from_row(row: Mapping[str, Any]) -> _Sample:
    valid_metrics: set[str] = set()
    dut = _probe_sample(row.get("ping_dut_loss"), row.get("ping_dut_rtt"), "dut", valid_metrics)
    wan = _probe_sample(row.get("ping_wan_loss"), row.get("ping_wan_rtt"), "wan", valid_metrics)
    dns_ok = row.get("dns_ok")
    if dns_ok is not None:
        valid_metrics.add("dns_success")
    http_code = _float_or_none(row.get("http_code"))
    http_ms = _float_or_none(row.get("http_ms"))
    if http_code is not None or http_ms is not None:
        valid_metrics.add("http_success")
    rx_bps = _float_or_none(row.get("rx_bps"))
    tx_bps = _float_or_none(row.get("tx_bps"))
    rx_mbps = None if rx_bps is None else rx_bps * 8 / 1_000_000
    tx_mbps = None if tx_bps is None else tx_bps * 8 / 1_000_000
    if rx_mbps is not None:
        valid_metrics.add("rx_mbps")
    if tx_mbps is not None:
        valid_metrics.add("tx_mbps")
    state = str(row.get("state") or "").strip().lower()
    return _Sample(
        state=state,
        online=state == "online" and bool(str(row.get("ip") or "").strip()),
        dut=dut,
        wan=wan,
        dns_ok=dns_ok,
        http_code=http_code,
        http_ms=http_ms,
        rx_mbps=rx_mbps,
        tx_mbps=tx_mbps,
        valid_metrics=frozenset(valid_metrics),
    )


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
    result: list[float] = []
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
    attributed: list[_AttributedRow] = []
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


def _build_charts(
    aggregates: Mapping[float, _BucketStats],
    *,
    starts: Sequence[float],
    bucket_s: float,
    expected_interval_s: float,
    events: tuple[ChartEvent, ...],
) -> TrendCharts:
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
        points: list[TrendPoint] = []
        for start in starts:
            stats = aggregates.get(start)
            if stats is None:
                points.append(TrendPoint(start, None))
            else:
                observation = stats.observed.get(key)
                if observation is None:
                    points.append(TrendPoint(start, value(stats)))
                else:
                    points.append(
                        TrendPoint(
                            start,
                            value(stats),
                            observation.first,
                            observation.last,
                            observation.gap_inside_bucket,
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
            2 * expected_interval_s,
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
        events=events,
    )


def _format_value(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:.2f}".rstrip("0").rstrip(".") + suffix


def _readouts(buckets: Mapping[float, _BucketStats]) -> tuple[dict[str, str], ...]:
    total = _BucketStats()
    for stats in buckets.values():
        total.merge(stats)
    values = (
        ("关联/DHCP 在线比例", _rate(total.online, total.samples), "%"),
        ("DUT 网关成功率", _rate(total.dut_success, total.dut_valid), "%"),
        ("WAN 公网成功率", _rate(total.wan_success, total.wan_valid), "%"),
        ("DNS 成功率", _rate(total.dns_success, total.dns_valid), "%"),
        ("HTTP 可达率", _rate(total.http_success, total.http_valid), "%"),
        ("DUT 平均 RTT", _average(total.dut_rtt_total, total.dut_rtt_count), " ms"),
        ("WAN 平均 RTT", _average(total.wan_rtt_total, total.wan_rtt_count), " ms"),
        ("DUT 平均丢包率", _average(total.dut_loss_total, total.dut_loss_count), "%"),
        ("WAN 平均丢包率", _average(total.wan_loss_total, total.wan_loss_count), "%"),
        ("接收平均速率", _average(total.rx_total, total.rx_count), " Mbps"),
        ("发送平均速率", _average(total.tx_total, total.tx_count), " Mbps"),
    )
    return tuple(
        {"label": label, "value": _format_value(value, unit)} for label, value, unit in values
    )


class TrendAccumulator:
    """Summarize validated samples in observation order without retaining raw rows."""

    def __init__(self, window_start: float, window_end: float, expected_interval_s: float) -> None:
        self.window_start = window_start
        self.window_end = window_end
        self.expected_interval_s = expected_interval_s
        self.bucket_s = _bucket_size(window_start, window_end)
        self.starts = [
            max(start, window_start)
            for start in _bucket_starts(window_start, window_end, self.bucket_s)
        ]
        self.mount_buckets: defaultdict[str, defaultdict[float, _BucketStats]] = defaultdict(
            lambda: defaultdict(_BucketStats)
        )
        self.dut_buckets: defaultdict[str, defaultdict[float, _BucketStats]] = defaultdict(
            lambda: defaultdict(_BucketStats)
        )
        self.all_buckets: defaultdict[float, _BucketStats] = defaultdict(_BucketStats)
        self._mount_last_valid: defaultdict[str, dict[str, float]] = defaultdict(dict)
        self._dut_last_valid: defaultdict[str, dict[str, float]] = defaultdict(dict)
        self._all_last_valid: dict[str, float] = {}
        self._mount_device_ids: dict[str, str] = {}
        self._unscoped_mounts: set[str] = set()
        self.last_state: dict[str, tuple[str, float]] = {}
        self.disconnects: defaultdict[str, list[ChartEvent]] = defaultdict(list)

    def _bucket_at(self, observed_at: float) -> float:
        return max((observed_at // self.bucket_s) * self.bucket_s, self.window_start)

    def _register_mounts(self, mounts: Sequence[Mapping[str, Any]]) -> None:
        for mount in mounts:
            self._mount_device_ids[str(mount["mount_id"])] = str(mount.get("device_id") or "")

    def _observe_valid_metrics(
        self,
        stats: _BucketStats,
        bucket: float,
        sample: _Sample,
        observed_at: float,
        last_valid: dict[str, float],
    ) -> None:
        for key in sample.valid_metrics:
            previous = last_valid.get(key)
            observation = stats.observed.get(key)
            if observation is None:
                observation = _MetricObservation(observed_at, observed_at, previous)
                stats.observed[key] = observation
            else:
                observation.previous = previous
                observation.last = observed_at
            if (
                previous is not None
                and self._bucket_at(previous) == bucket
                and observed_at - previous > 2 * self.expected_interval_s
            ):
                observation.gap_inside_bucket = True
            last_valid[key] = observed_at

    def add_sample(self, mount_id: str, row: Mapping[str, Any], observed_at: float) -> None:
        bucket = self._bucket_at(observed_at)
        sample = _sample_from_row(row)
        device_id = str(row.get("device_id") or self._mount_device_ids.get(mount_id) or "")
        scopes = [(self.mount_buckets[mount_id][bucket], self._mount_last_valid[mount_id])]
        if device_id:
            scopes.extend(
                (
                    (self.dut_buckets[device_id][bucket], self._dut_last_valid[device_id]),
                    (self.all_buckets[bucket], self._all_last_valid),
                )
            )
        else:
            self._unscoped_mounts.add(mount_id)
        for stats, last_valid in scopes:
            stats.add(sample)
            self._observe_valid_metrics(stats, bucket, sample, observed_at, last_valid)

        state = sample.state
        if state not in ("online", "offline", "disconnect"):
            return
        previous = self.last_state.get(mount_id)
        self.last_state[mount_id] = (state, observed_at)
        if state == "disconnect" and (
            previous is None
            or previous[0] != "disconnect"
            or observed_at - previous[1] > 2 * self.expected_interval_s
        ):
            self.disconnects[mount_id].append(
                ChartEvent(observed_at, "disconnect", "关联断开", str(row["device_id"]), mount_id)
            )

    def _selection(
        self,
        key: str,
        label: str,
        buckets: Mapping[float, _BucketStats],
        events: Sequence[ChartEvent],
        *,
        device_id: str | None = None,
        mount_id: str | None = None,
    ) -> TrendSelection:
        return TrendSelection(
            key,
            label,
            device_id,
            mount_id,
            _build_charts(
                buckets,
                starts=self.starts,
                bucket_s=self.bucket_s,
                expected_interval_s=self.expected_interval_s,
                events=tuple(sorted(events, key=lambda event: event.at)),
            ),
            _readouts(buckets),
        )

    def build(
        self,
        mounts: Sequence[Mapping[str, Any]],
        *,
        device_ids: Sequence[str] | None = None,
        device_names: Mapping[str, str] | None = None,
    ) -> TrendReportData:
        names = device_names or {}
        self._register_mounts(mounts)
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
        dut_selections: list[TrendSelection] = []
        client_selections: list[TrendSelection] = []
        dut_events: defaultdict[str, list[ChartEvent]] = defaultdict(list)
        all_events: list[ChartEvent] = []
        fallback_names: dict[str, str] = {}
        empty_buckets: dict[float, _BucketStats] = {}

        for mount in sorted_mounts:
            mount_id = str(mount["mount_id"])
            device_id = str(mount.get("device_id") or "")
            device_name = str(mount.get("device_name") or device_id)
            fallback_names.setdefault(device_id, device_name)
            buckets = self.mount_buckets.get(mount_id, empty_buckets)
            if mount_id in self._unscoped_mounts:
                for start, stats in buckets.items():
                    self.dut_buckets[device_id][start].merge(stats)
                    self.all_buckets[start].merge(stats)
                self._unscoped_mounts.discard(mount_id)
            events = self.disconnects.get(mount_id, ())
            dut_events[device_id].extend(events)
            all_events.extend(events)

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
                f"{device_name} {mount.get('client_type')} #{mount.get('index')} "
                f"{mount.get('mac')} "
                f"（{started_text} 至 {ended_text}）"
            )
            client_selections.append(
                self._selection(
                    mount_id, label, buckets, events, device_id=device_id, mount_id=mount_id
                )
            )

        default = self._selection("all", "全部 DUT", self.all_buckets, all_events)
        dut_selections.append(default)
        for device_id in device_ids if device_ids is not None else sorted(fallback_names):
            dut_selections.append(
                self._selection(
                    device_id,
                    names.get(device_id) or fallback_names.get(device_id, device_id),
                    self.dut_buckets.get(device_id, empty_buckets),
                    dut_events.get(device_id, ()),
                    device_id=device_id,
                )
            )
        return TrendReportData(
            tuple(dut_selections),
            (replace(default, label="全部客户端"), *client_selections),
            default.charts.events,
            self.window_start,
            self.window_end,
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
    accumulator = TrendAccumulator(window_start, window_end, expected_interval_s)
    accumulator._register_mounts(mounts)
    for item in _attributed_rows(rows, mounts, window_start, window_end):
        accumulator.add_sample(str(item.mount["mount_id"]), item.row, item.observed_at)
    return accumulator.build(mounts, device_ids=device_ids, device_names=device_names)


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
            if previous.gap_inside_bucket or point.gap_inside_bucket:
                segments.append(current)
                current = []
            elif previous.last_observed is not None and point.first_observed is not None:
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
    compact: bool = False,
    show_title: bool = True,
) -> str:
    width = 520.0 if compact else 900.0
    title_offset = 0 if show_title else 20
    legend_offset = 18 if compact and len(series) > 2 else 0
    height = 230.0 - title_offset + legend_offset
    left = 55.0
    right = width - 65.0
    top = 52.0 - title_offset + legend_offset
    bottom = 190.0 - title_offset + legend_offset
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
    ]
    if show_title:
        parts.append(
            f'<text x="{left:.1f}" y="22" font-size="15" font-weight="700" fill="#14262a">{escape(title)}</text>'  # noqa: E501
        )
    legend_x = left
    legend_y = 37 - title_offset
    font_size = 14 if compact else 10
    for index, item in enumerate(series):
        if legend_offset and index == 2:
            legend_x = left
            legend_y += legend_offset
        dash = ' stroke-dasharray="5 3"' if item.dashed else ""
        parts.append(
            f'<line x1="{legend_x:.1f}" y1="{legend_y}" x2="{legend_x + 22:.1f}" y2="{legend_y}" stroke="{escape(item.color, quote=True)}" stroke-width="2"{dash}/>'  # noqa: E501
        )
        label = f"{item.label} ({item.unit})"
        parts.append(
            f'<text x="{legend_x + 28:.1f}" y="{legend_y + 4}" font-size="{font_size}" fill="#425b61">{escape(label)}</text>'  # noqa: E501
        )
        legend_x += max(188.0 if compact else 170.0, len(label) * 8.0)
    for tick in range(5):
        ratio = tick / 4
        y = top + ratio * (bottom - top)
        value = left_max - ratio * (left_max - left_min)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#e2eaec"/>')
        parts.append(
            f'<text x="{left - 8:.1f}" y="{y + 3:.1f}" text-anchor="end" font-size="{font_size}" fill="#5e7479">{value:.1f}</text>'  # noqa: E501
        )
        if has_right:
            right_value = right_high - ratio * (right_high - right_low)
            parts.append(
                f'<text x="{right + 8:.1f}" y="{y + 3:.1f}" font-size="10" fill="#5e7479">{right_value:.1f}</text>'  # noqa: E501
            )
    for item in series:
        for segment in _segments(item.points, item.gap_limit_s):
            pixels = [
                (x_of(point.x), y_of(point.y, item.axis))
                for point in segment
                if point.y is not None
            ]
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
        if compact:
            continue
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
            f'<text x="{x:.1f}" y="{bottom + 22:.1f}" text-anchor="middle" font-size="{font_size}" fill="#5e7479">{timestamp}</text>'  # noqa: E501
        )
    parts.append("</svg>")
    return "".join(parts)
