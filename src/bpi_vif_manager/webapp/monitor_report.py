"""Read-only monitoring reports rendered as white-theme HTML and UTF-8 Markdown."""

from __future__ import annotations

import math
import os
import re
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from html import escape, unescape
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal
from uuid import uuid4

from bpi_vif_manager.webapp.jobs import JobCancelledError
from bpi_vif_manager.webapp.monitor import (
    EXPORT_CHUNK_SIZE,
    RAW_RETENTION_S,
    SAMPLE_COLUMNS,
    MonitorStore,
)
from bpi_vif_manager.webapp.probes import ProbeTargets
from bpi_vif_manager.webapp.report_charts import ChartEvent, TrendReportData, build_trend_report
from bpi_vif_manager.webapp.report_html import render_html_report
from bpi_vif_manager.webapp.report_model import normalize_mac
from bpi_vif_manager.webapp.report_verdict import (
    BusinessEvidence,
    ClientEvidence,
    ClientVerdict,
    DutClientResult,
    DutVerdict,
    ProbeEvidence,
    evaluate_client,
    evaluate_dut,
)

_TERMINAL = frozenset({"success", "failed", "stopped"})
_STATE_NAMES = {
    "online": "在线",
    "offline": "已关联无地址",
    "disconnect": "未关联",
}


@dataclass(frozen=True, slots=True)
class ReportRequest:
    """Immutable job request fixed when the report is accepted."""

    device_ids: tuple[str, ...]
    device_names: Mapping[str, str]
    client_type: str
    start: float
    end: float
    accepted_at: float
    expected_interval_s: float
    range_mode: Literal["lifetime", "custom"] = "custom"
    probe_targets: ProbeTargets = field(default_factory=ProbeTargets)

    def __post_init__(self) -> None:
        device_ids = tuple(dict.fromkeys(str(value) for value in self.device_ids))
        names = {str(key): str(value) for key, value in self.device_names.items()}
        client_type = str(self.client_type).strip().lower()
        if client_type not in ("all", "wired", "wireless"):
            raise ValueError("invalid report client type")
        start = _finite(self.start, "start")
        end = _finite(self.end, "end")
        accepted_at = _finite(self.accepted_at, "accepted_at")
        interval = _finite(self.expected_interval_s, "expected_interval_s")
        if not start < end:
            raise ValueError("invalid report range")
        if interval <= 0:
            raise ValueError("expected_interval_s must be positive")
        if self.range_mode not in ("lifetime", "custom"):
            raise ValueError("invalid report range mode")
        if not isinstance(self.probe_targets, ProbeTargets):
            raise ValueError("invalid report probe targets")
        object.__setattr__(self, "device_ids", device_ids)
        object.__setattr__(self, "device_names", MappingProxyType(names))
        object.__setattr__(self, "client_type", client_type)
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)
        object.__setattr__(self, "accepted_at", accepted_at)
        object.__setattr__(self, "expected_interval_s", interval)
        object.__setattr__(self, "range_mode", self.range_mode)


@dataclass(frozen=True, slots=True)
class ReportResult:
    path: str
    mounts: int
    raw_samples: int
    rollup_rows: int
    attempts: int
    report_from: float
    report_to: float
    verdict: Literal["pass", "fail", "inconclusive"] = "inconclusive"
    passed_clients: int = 0
    failed_clients: int = 0
    inconclusive_clients: int = 0
    dut_verdicts: tuple[dict[str, Any], ...] = ()
    html_path: str = ""
    readouts: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class ReportBuild:
    markdown: str
    html: str
    trend_data: TrendReportData
    readouts: tuple[dict[str, str], ...]
    dut_verdicts: tuple[DutVerdict, ...]
    mounts: int
    raw_samples: int
    rollup_rows: int
    attempts: int
    report_from: float
    report_to: float
    verdict: Literal["pass", "fail", "inconclusive"]
    passed_clients: int
    failed_clients: int
    inconclusive_clients: int


@dataclass(frozen=True)
class ClientReportRow:
    mount: dict[str, Any]
    stats: MountStats
    evidence: ClientEvidence
    verdict: ClientVerdict


def _finite(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be finite") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _number(value: Any) -> str:
    if value is None:
        return "—"
    number = float(value)
    if number == 0:
        return "0"
    if abs(number) >= 100 or number.is_integer():
        return f"{number:.0f}"
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _value_unit(value: Any, unit: str) -> str:
    return "—" if value is None else f"{_number(value)} {unit}"


def _bytes(value: Any) -> str:
    return "—" if value is None else f"{int(value)} B"


def _percent(ratio: float | None) -> str:
    if ratio is None:
        return "—"
    return _number(ratio * 100) + "%"


def _iso(value: float | None) -> str:
    if value is None:
        return "—"
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (
        (epoch + timedelta(seconds=float(value)))
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


_EMAIL_PATTERN = re.compile(r"(\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b)")
_VERDICT_WORDS = re.compile(r"失败|通过|待确认|PASS|FAIL")


def _neutralize_text(value: Any) -> str:
    return _VERDICT_WORDS.sub("", str(value if value is not None else "—"))


def _md_plain(text: str) -> str:
    text = text.replace("\\", "\\\\")
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"[\r\n]+", " ", text)
    text = re.sub(r"^(\s*)([-+])", r"\1\\\2", text)
    text = re.sub(
        r"\b([A-Za-z][A-Za-z0-9+.-]*):/{2}",
        lambda match: match.group(1) + "\\:\\/\\/",
        text,
    )
    text = re.sub(r"\bwww\.", lambda _match: "www\\.", text)
    return re.sub(r"([`*_{}\[\]()#+!~|>])", r"\\\1", text)


def _md(value: Any) -> str:
    text = _neutralize_text(value)
    parts = _EMAIL_PATTERN.split(text)
    return "".join(
        "`" + part + "`" if _EMAIL_PATTERN.fullmatch(part) else _md_plain(part) for part in parts
    )


def _source_label(value: Any) -> str:
    labels = {
        "created": "created（创建）",
        "discovered": "discovered（发现）",
        "deleted": "deleted（删除）",
        "cleanup": "cleanup（清理）",
        "absence_seen": "absence_seen（观察消失）",
        "replaced": "replaced（替换）",
    }
    text = str(value or "")
    return labels.get(text, text or "—")


def _mount_boundary(mount: dict, window_end: float) -> tuple[str, str, str]:
    ended_at = _float_or_none(mount.get("ended_at"))
    if ended_at is None:
        return "—", "—", "尚未确认结束"
    if ended_at > window_end:
        return "—（截止后确认）", "—", "截止时尚未确认结束"
    return (
        _iso(ended_at),
        _md(_source_label(mount.get("end_source"))),
        "已结束（观察边界）",
    )


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(str(value) for value in row) + " |" for row in rows)
    return lines


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


@dataclass
class Metric:
    count: int = 0
    total: float = 0.0
    minimum: float | None = None
    maximum: float | None = None

    def add(self, value: Any) -> None:
        number = _float_or_none(value)
        if number is None:
            return
        self.count += 1
        self.total += number
        self.minimum = number if self.minimum is None else min(self.minimum, number)
        self.maximum = number if self.maximum is None else max(self.maximum, number)

    @property
    def average(self) -> float | None:
        return self.total / self.count if self.count else None


@dataclass
class ProbeStats:
    success: int = 0
    valid: int = 0
    loss: Metric = field(default_factory=Metric)
    success_rtt: Metric = field(default_factory=Metric)

    def add(self, loss_value: Any, rtt_value: Any) -> None:
        loss = _float_or_none(loss_value)
        rtt = _float_or_none(rtt_value)
        if loss is not None and not 0 <= loss <= 1:
            loss = None
        if loss is None and rtt is None:
            return
        self.valid += 1
        successful = (loss is not None and loss < 1) or (loss is None and rtt is not None)
        if successful:
            self.success += 1
            self.success_rtt.add(rtt)
        self.loss.add(loss)


@dataclass
class SampleStats:
    samples: int = 0
    online_with_ip: int = 0
    states: Counter[str] = field(default_factory=Counter)
    ips: Counter[str] = field(default_factory=Counter)
    dut: ProbeStats = field(default_factory=ProbeStats)
    wan: ProbeStats = field(default_factory=ProbeStats)
    dns_ok: int = 0
    dns_valid: int = 0
    dns_ms: Metric = field(default_factory=Metric)
    http_reachable: int = 0
    http_valid: int = 0
    http_codes: Counter[str] = field(default_factory=Counter)
    http_ms: Metric = field(default_factory=Metric)
    rssi: Metric = field(default_factory=Metric)
    tx_rate: Metric = field(default_factory=Metric)
    rx_rate: Metric = field(default_factory=Metric)
    rx_mbps: Metric = field(default_factory=Metric)
    tx_mbps: Metric = field(default_factory=Metric)

    def add_raw(self, row: dict) -> None:
        self.samples += 1
        state = str(row.get("state") or "").strip().lower()
        self.states[state if state in _STATE_NAMES else "unknown"] += 1
        ip = str(row.get("ip") or "").strip()
        if ip:
            self.ips[ip] += 1
            if state == "online":
                self.online_with_ip += 1
        self.dut.add(row.get("ping_dut_loss"), row.get("ping_dut_rtt"))
        self.wan.add(row.get("ping_wan_loss"), row.get("ping_wan_rtt"))
        dns_ok = row.get("dns_ok")
        if dns_ok is not None:
            self.dns_valid += 1
            self.dns_ok += 1 if bool(dns_ok) else 0
        self.dns_ms.add(row.get("dns_ms"))
        http_code = _int_or_none(row.get("http_code"))
        http_ms = _float_or_none(row.get("http_ms"))
        if http_code is not None or http_ms is not None:
            self.http_valid += 1
        if http_code is not None:
            self.http_codes[str(http_code)] += 1
            if http_code > 0:
                self.http_reachable += 1
        self.http_ms.add(http_ms)
        self.rssi.add(row.get("rssi"))
        self.tx_rate.add(row.get("tx_rate"))
        self.rx_rate.add(row.get("rx_rate"))
        rx_bps = _float_or_none(row.get("rx_bps"))
        tx_bps = _float_or_none(row.get("tx_bps"))
        self.rx_mbps.add(None if rx_bps is None else rx_bps * 8 / 1_000_000)
        self.tx_mbps.add(None if tx_bps is None else tx_bps * 8 / 1_000_000)


def _rates_are_valid(
    previous_at: float | None,
    previous_counter: tuple[float, int, int] | None,
    observed_at: float,
    rx_bytes: int | None,
    tx_bytes: int | None,
    interval: float,
) -> bool:
    if previous_at is None or previous_counter is None or rx_bytes is None or tx_bytes is None:
        return False
    previous_at, previous_rx, previous_tx = previous_counter
    return (
        0 < observed_at - previous_at <= 2 * interval
        and rx_bytes >= previous_rx
        and tx_bytes >= previous_tx
    )


@dataclass
class MountStats:
    mount: dict
    observable_start: float
    observable_end: float
    stats: SampleStats = field(default_factory=SampleStats)
    buckets: dict[float, SampleStats] = field(default_factory=dict)
    raw_count: int = 0
    first_sample: float | None = None
    last_sample: float | None = None
    last_state: str | None = None
    last_state_at: float | None = None
    disconnects: int = 0
    counter_previous: dict[str, tuple[float, int, int]] = field(default_factory=dict)
    rate_validity: dict[tuple[str, float], bool] = field(default_factory=dict)
    last_counter_iface: str | None = None
    rx_delta: int = 0
    tx_delta: int = 0
    has_counter_pair: bool = False
    counter_gaps: int = 0
    sample_gaps: int = 0
    gap_intervals: list[tuple[float, float]] = field(default_factory=list)

    def add_sample(
        self, row: dict, observed_at: float, bucket_start: float, interval: float
    ) -> None:
        self.raw_count += 1
        previous_sample_at = self.last_sample
        if self.last_sample is not None and observed_at - self.last_sample > 2 * interval:
            self.sample_gaps += 1
            self.gap_intervals.append((self.last_sample, observed_at))
        self.first_sample = (
            observed_at if self.first_sample is None else min(self.first_sample, observed_at)
        )
        self.last_sample = (
            observed_at if self.last_sample is None else max(self.last_sample, observed_at)
        )
        state = str(row.get("state") or "").strip().lower()
        valid_state = state if state in _STATE_NAMES else None
        if valid_state is not None:
            if (
                self.last_state is not None
                and self.last_state_at is not None
                and observed_at - self.last_state_at <= 2 * interval
                and valid_state == "disconnect"
                and self.last_state != "disconnect"
            ):
                self.disconnects += 1
            self.last_state = valid_state
            self.last_state_at = observed_at

        iface = str(row.get("iface") or "").strip()
        rx_bytes = _int_or_none(row.get("rx_bytes"))
        tx_bytes = _int_or_none(row.get("tx_bytes"))
        previous_counter = self.counter_previous.get(iface) if iface else None
        if iface and self.last_counter_iface is not None and iface != self.last_counter_iface:
            if self.counter_previous:
                self.counter_gaps += 1
            self.counter_previous.clear()
            previous_counter = None
        if iface:
            self.last_counter_iface = iface
        previous = self.counter_previous.get(iface) if iface else None
        rates_valid = _rates_are_valid(
            previous_sample_at, previous_counter, observed_at, rx_bytes, tx_bytes, interval
        )
        self.rate_validity[(str(row.get("iface") or ""), observed_at)] = rates_valid
        row_for_stats = dict(row)
        if not rates_valid:
            row_for_stats["rx_bps"] = None
            row_for_stats["tx_bps"] = None
        self.stats.add_raw(row_for_stats)
        self.buckets.setdefault(bucket_start, SampleStats()).add_raw(row_for_stats)
        if iface and rx_bytes is not None and tx_bytes is not None:
            if previous is not None:
                previous_at, previous_rx, previous_tx = previous
                gap = observed_at - previous_at
                if 0 < gap <= 2 * interval and rx_bytes >= previous_rx and tx_bytes >= previous_tx:
                    self.rx_delta += rx_bytes - previous_rx
                    self.tx_delta += tx_bytes - previous_tx
                    self.has_counter_pair = True
                else:
                    self.counter_gaps += 1
            self.counter_previous[iface] = (observed_at, rx_bytes, tx_bytes)
        else:
            if previous is not None:
                self.counter_gaps += 1
            if iface:
                self.counter_previous.pop(iface, None)
            else:
                self.counter_previous.clear()


@dataclass
class ObservationGroup:
    device_id: str
    client_type: str
    index: int
    mac: str
    device_name: str = ""
    first_observed: float | None = None
    last_observed: float | None = None
    sample_count: int = 0
    stats: SampleStats = field(default_factory=SampleStats)
    buckets: dict[float, SampleStats] = field(default_factory=dict)
    markers: Counter[str] = field(default_factory=Counter)
    counter_previous: dict[str, tuple[float, int, int]] = field(default_factory=dict)
    last_counter_iface: str | None = None

    def add_sample(
        self, row: dict, observed_at: float, bucket_start: float, interval: float = 5.0
    ) -> None:
        previous_sample_at = self.last_observed
        self.sample_count += 1
        self.first_observed = (
            observed_at if self.first_observed is None else min(self.first_observed, observed_at)
        )
        self.last_observed = (
            observed_at if self.last_observed is None else max(self.last_observed, observed_at)
        )
        if not self.device_name:
            self.device_name = str(row.get("device_name") or "")
        iface = str(row.get("iface") or "").strip()
        rx_bytes = _int_or_none(row.get("rx_bytes"))
        tx_bytes = _int_or_none(row.get("tx_bytes"))
        previous_counter = self.counter_previous.get(iface) if iface else None
        if iface and self.last_counter_iface is not None and iface != self.last_counter_iface:
            self.counter_previous.clear()
            previous_counter = None
        if iface:
            self.last_counter_iface = iface
        rates_valid = _rates_are_valid(
            previous_sample_at, previous_counter, observed_at, rx_bytes, tx_bytes, interval
        )
        row_for_stats = dict(row)
        if not rates_valid:
            row_for_stats["rx_bps"] = None
            row_for_stats["tx_bps"] = None
        self.stats.add_raw(row_for_stats)
        self.buckets.setdefault(bucket_start, SampleStats()).add_raw(row_for_stats)
        if iface and rx_bytes is not None and tx_bytes is not None:
            self.counter_previous[iface] = (observed_at, rx_bytes, tx_bytes)
        elif iface:
            self.counter_previous.pop(iface, None)
        else:
            self.counter_previous.clear()
        self.markers[str(row.get("report_mount_id") or "无标记")] += 1


def select_verdict_mounts(
    mounts: Sequence[Mapping[str, Any]],
    *,
    range_mode: Literal["lifetime", "custom"],
    start: float,
    end: float,
) -> list[dict[str, Any]]:
    eligible: list[dict[str, Any]] = []
    for mount in mounts:
        if str(mount.get("start_source") or "") != "created":
            continue
        started_at = _float_or_none(mount.get("started_at"))
        if started_at is None or not start <= started_at < end:
            continue
        eligible.append(dict(mount))
    if range_mode == "custom":
        selected = eligible
    else:
        latest: dict[tuple[str, str, int], dict[str, Any]] = {}
        for mount in eligible:
            key = (
                str(mount.get("device_id") or ""),
                str(mount.get("client_type") or ""),
                _int_or_none(mount.get("index")) or 0,
            )
            current = latest.get(key)
            candidate_order = (
                float(mount["started_at"]),
                str(mount.get("mount_id") or ""),
            )
            current_order = (
                (
                    float(current["started_at"]),
                    str(current.get("mount_id") or ""),
                )
                if current is not None
                else None
            )
            if current_order is None or candidate_order > current_order:
                latest[key] = mount
        selected = list(latest.values())
    return sorted(
        selected,
        key=lambda mount: (
            str(mount.get("device_id") or ""),
            str(mount.get("client_type") or ""),
            _int_or_none(mount.get("index")) or 0,
            float(mount["started_at"]),
            str(mount.get("mount_id") or ""),
        ),
    )


def build_client_evidence(
    mount: Mapping[str, Any],
    stats: MountStats,
    business: Sequence[BusinessEvidence],
    request: ReportRequest,
    observable_start: float,
    observable_end: float,
) -> ClientEvidence:
    mount_id = str(mount["mount_id"])
    device_id = str(mount["device_id"])
    device_name = request.device_names.get(device_id, device_id)
    label = f"{device_name} {mount['client_type']} #{mount['index']} {mount['mac']}"
    states = stats.stats.states
    return ClientEvidence(
        mount_id=mount_id,
        label=label,
        device_id=device_id,
        client_type=str(mount["client_type"]),
        index=int(mount["index"]),
        mac=str(mount["mac"]),
        observable_start=observable_start,
        observable_end=observable_end,
        sample_count=stats.raw_count,
        expected_interval_s=request.expected_interval_s,
        online_samples=stats.stats.online_with_ip,
        valid_state_samples=sum(states[state] for state in ("online", "offline", "disconnect")),
        disconnect_count=stats.disconnects,
        disconnect_samples=stats.stats.states["disconnect"],
        dut=ProbeEvidence(
            stats.stats.dut.success,
            stats.stats.dut.valid,
            stats.stats.dut.loss.average,
        ),
        wan=ProbeEvidence(
            stats.stats.wan.success,
            stats.stats.wan.valid,
            stats.stats.wan.loss.average,
        ),
        wan_required=bool(request.probe_targets.wan),
        dns_success=stats.stats.dns_ok,
        dns_valid=stats.stats.dns_valid,
        dns_required=bool(request.probe_targets.dns),
        http_reachable=stats.stats.http_reachable,
        http_valid=stats.stats.http_valid,
        http_required=bool(request.probe_targets.http_url),
        business_attempts=tuple(business),
    )


@dataclass
class RollupGroup:
    device_id: str
    client_type: str
    index: int
    mac: str
    minute_count: int = 0
    first_minute: float | None = None
    last_minute: float | None = None
    stats: SampleStats = field(default_factory=SampleStats)
    buckets: dict[float, SampleStats] = field(default_factory=dict)
    device_name: str = ""

    def add_minute(self, row: dict, bucket_start: float) -> None:
        minute = float(row["ts"])
        self.minute_count += 1
        self.first_minute = minute if self.first_minute is None else min(self.first_minute, minute)
        self.last_minute = minute if self.last_minute is None else max(self.last_minute, minute)
        self.stats.add_raw(row)
        self.buckets.setdefault(bucket_start, SampleStats()).add_raw(row)
        if not self.device_name:
            self.device_name = str(row.get("device_name") or "")


def _bucket_size(window_start: float, window_end: float) -> float:
    length = window_end - window_start
    if length <= 2 * 3600:
        return 60.0
    if length <= 24 * 3600:
        return 300.0
    if length <= 7 * 86400:
        return 3600.0
    return 86400.0


def _client_filter(client_type: str) -> tuple[str, tuple[Any, ...]]:
    if client_type == "all":
        return "", ()
    return ' AND "client_type" = ?', (client_type,)


def _mount_identity_matches(row: dict, mount: dict, observed_at: float) -> bool:
    if str(row.get("device_id")) != str(mount["device_id"]):
        return False
    if str(row.get("client_type")) != str(mount["client_type"]):
        return False
    if _int_or_none(row.get("index")) != _int_or_none(mount["index"]):
        return False
    if normalize_mac(row.get("mac")) != normalize_mac(mount["mac"]):
        return False
    started_at = float(mount["started_at"])
    ended_at = _float_or_none(mount["ended_at"])
    return observed_at >= started_at and (ended_at is None or observed_at < ended_at)


def _probe_text(name: str, probe: ProbeStats) -> str:
    return (
        f"{name} 成功 {probe.success} / 有效 {probe.valid}；"
        f"平均丢包率 {_percent(probe.loss.average)}；"
        f"成功 RTT {_value_unit(probe.success_rtt.average, 'ms')}"
    )


def _common_metric_cells(stats: SampleStats) -> list[str]:
    return [
        f"{stats.samples}",
        f"{stats.dut.success}/{stats.dut.valid}",
        _percent(stats.dut.loss.average),
        f"{stats.wan.success}/{stats.wan.valid}",
        _percent(stats.wan.loss.average),
        _value_unit(stats.rssi.average, "dBm"),
        _value_unit(stats.rx_mbps.average, "Mbps"),
        _value_unit(stats.tx_mbps.average, "Mbps"),
    ]


def _business_view(row: dict, window_start: float, window_end: float) -> dict | None:
    queued_at = float(row["queued_at"])
    started_at = _float_or_none(row["started_at"])
    finished_at = _float_or_none(row["finished_at"])
    observed_at = float(row["observed_at"])
    record_end = finished_at if finished_at is not None else observed_at
    if record_end <= window_start or queued_at >= window_end:
        return None
    late_observation = observed_at > window_end
    late_confirmation = finished_at is not None and finished_at > window_end
    clipped = queued_at < window_start or late_confirmation or late_observation
    status = str(row["status"])
    confirmed = (
        status in _TERMINAL
        and finished_at is not None
        and finished_at <= window_end
        and not late_observation
    )
    if confirmed:
        visible_status = {"success": "成功", "failed": "失败", "stopped": "已停止"}[status]
        exit_code = _int_or_none(row["exit_code"])
        visible_observed = observed_at if observed_at <= window_end else None
    else:
        if started_at is not None and started_at <= window_end:
            visible_status = "运行中"
        else:
            visible_status = "排队中"
        exit_code = None
        visible_observed = observed_at if observed_at <= window_end else None
    visible_started = started_at if started_at is not None and started_at <= window_end else None
    rx_value = row.get("rx_bytes_delta") if observed_at <= window_end else None
    return {
        "row": row,
        "clipped": clipped,
        "confirmed": confirmed,
        "late_observation": late_observation,
        "late_confirmation": late_confirmation,
        "status": visible_status,
        "exit_code": exit_code,
        "observed_at": visible_observed,
        "started_at": visible_started,
        "rx_value": rx_value,
        "rx_suppressed": row.get("rx_bytes_delta") is not None and observed_at > window_end,
        "partial": clipped or not confirmed,
    }


def _verdict_label(status: str) -> str:
    return {"pass": "通过", "fail": "失败", "inconclusive": "待确认"}[status]


def _format_reason(reason) -> str:
    actual = reason.actual
    threshold = reason.threshold
    if actual is None or threshold is None:
        return reason.message
    labels = {
        "association_dhcp": "关联/DHCP ",
        "dut_gateway": "DUT ",
        "dut_gateway_loss": "DUT ",
        "wan": "WAN ",
        "wan_loss": "WAN ",
        "dns": "DNS ",
        "http": "HTTP ",
    }
    message = labels.get(reason.code, "") + reason.message
    if reason.value_kind == "ratio":
        actual_text = f"{float(actual):.1%}"
        threshold_text = f"{float(threshold):.1%}"
        return f"{message}；实际 {actual_text}，阈值 {threshold_text}"
    actual_text = f"{_number(actual)} {reason.unit}"
    threshold_text = f"{_number(threshold)} {reason.unit}"
    requirement = "要求" if float(threshold) == 0 else "要求至少"
    return f"{message}；实际 {actual_text}，{requirement} {threshold_text}"


def _check_summary(verdict: ClientVerdict, *names: str) -> str:
    checks = [check for check in verdict.checks if check.name in names]
    if not checks or all(check.status == "not_applicable" for check in checks):
        return "不适用"
    if any(check.status == "fail" for check in checks):
        status = "fail"
    elif any(check.status == "inconclusive" for check in checks):
        status = "inconclusive"
    else:
        status = "pass"
    message = "；".join(check.message for check in checks if check.message)
    return f"{_verdict_label(status)}：{message}"


def _association_summary(verdict: ClientVerdict) -> str:
    return _check_summary(
        verdict,
        "association_dhcp_samples",
        "association_dhcp",
        "disconnect_samples",
        "disconnects",
    )


def _probe_summary(verdict: ClientVerdict, name: str) -> str:
    return _check_summary(verdict, name, f"{name}_samples", f"{name}_loss")


def _availability_summary(verdict: ClientVerdict, name: str) -> str:
    return _check_summary(verdict, name, f"{name}_samples")


def _business_summary(verdict: ClientVerdict) -> str:
    return _check_summary(
        verdict,
        "business_downloads",
        "business_missing",
        "business_late",
        "business_late_confirmation",
        "business_clipped",
        "business_unconfirmed",
    )


def _probe_metric_text(name: str, probe: ProbeStats) -> str:
    return (
        f"{name} 成功 {probe.success} / 有效 {probe.valid}；"
        f"平均丢包率 {_percent(probe.loss.average)}；"
        f"成功 RTT {_value_unit(probe.success_rtt.average, 'ms')}"
    )


def _client_reason_text(verdict: ClientVerdict) -> str:
    return "；".join(_format_reason(reason) for reason in verdict.reasons) or "—"


def _client_failure_line(row: ClientReportRow) -> str:
    label = _md(row.evidence.label)
    mount_id = _md(row.evidence.mount_id)
    reason = _md(_client_reason_text(row.verdict))
    return f"- {label}（挂载 {mount_id}）：首要原因：{reason}"


def _scope_names(request: ReportRequest, ids: Sequence[str]) -> str:
    return (
        ", ".join(_md(request.device_names.get(device_id, device_id)) for device_id in ids) or "—"
    )


def _groups_time_span(groups: Mapping) -> str:
    starts = []
    ends = []
    for group in groups.values():
        start = getattr(group, "first_observed", getattr(group, "first_minute", None))
        end = getattr(group, "last_observed", getattr(group, "last_minute", None))
        if start is not None:
            starts.append(float(start))
        if end is not None:
            ends.append(float(end))
    if not starts or not ends:
        return "—"
    return f"{_iso(min(starts))} 至 {_iso(max(ends))}"


def _neutral_status(status: str) -> str:
    return {
        "success": "已完成",
        "failed": "已停止",
        "stopped": "已停止",
        "running": "运行中",
        "queued": "排队中",
        "成功": "已完成",
        "失败": "已停止",
        "已停止": "已停止",
        "运行中": "运行中",
        "排队中": "排队中",
    }.get(status, status)


def _html_escape(value: Any) -> str:
    decoded = unescape(str(value if value is not None else "—"))
    plain = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>])", r"\1", decoded)
    return escape(_neutralize_text(plain), quote=True)


def _html_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    head = "".join(f"<th>{_html_escape(header)}</th>" for header in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{_html_escape(value)}</td>" for value in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _percent_value(value: float | None) -> str:
    return "—" if value is None else _number(value) + "%"


def _average_value(metric) -> float | None:
    return metric.average if metric is not None else None


def _aggregate_readouts(rows: Sequence[ClientReportRow]) -> list[tuple[str, str]]:
    sample_count = sum(row.evidence.sample_count for row in rows)
    online_samples = sum(row.evidence.online_samples for row in rows)

    def ratio(success: int, valid: int) -> float | None:
        return success / valid * 100 if valid else None

    def metric_value(stats, path: str):
        value = stats
        for part in path.split("."):
            value = getattr(value, part)
        return value

    def weighted(metric: str) -> float | None:
        total = sum(metric_value(row.stats.stats, metric).total for row in rows)
        count = sum(metric_value(row.stats.stats, metric).count for row in rows)
        return total / count if count else None

    return [
        ("关联/DHCP 在线比例", _percent_value(ratio(online_samples, sample_count))),
        (
            "DUT 网关成功率",
            _percent_value(
                ratio(
                    sum(row.stats.stats.dut.success for row in rows),
                    sum(row.stats.stats.dut.valid for row in rows),
                )
            ),
        ),
        (
            "WAN 公网成功率",
            _percent_value(
                ratio(
                    sum(row.stats.stats.wan.success for row in rows),
                    sum(row.stats.stats.wan.valid for row in rows),
                )
            ),
        ),
        (
            "DNS 成功率",
            _percent_value(
                ratio(
                    sum(row.stats.stats.dns_ok for row in rows),
                    sum(row.stats.stats.dns_valid for row in rows),
                )
            ),
        ),
        (
            "HTTP 可达率",
            _percent_value(
                ratio(
                    sum(row.stats.stats.http_reachable for row in rows),
                    sum(row.stats.stats.http_valid for row in rows),
                )
            ),
        ),
        (
            "DUT 平均 RTT",
            _value_unit(weighted("dut.success_rtt"), "ms"),
        ),
        (
            "WAN 平均 RTT",
            _value_unit(weighted("wan.success_rtt"), "ms"),
        ),
        (
            "DUT 平均丢包率",
            _percent_value(
                (weighted("dut.loss") or 0) * 100
                if sum(row.stats.stats.dut.loss.count for row in rows)
                else None
            ),
        ),
        (
            "WAN 平均丢包率",
            _percent_value(
                (weighted("wan.loss") or 0) * 100
                if sum(row.stats.stats.wan.loss.count for row in rows)
                else None
            ),
        ),
        ("接收平均速率", _value_unit(weighted("rx_mbps"), "Mbps")),
        ("发送平均速率", _value_unit(weighted("tx_mbps"), "Mbps")),
    ]


def _client_metric_values(row: ClientReportRow, request: ReportRequest) -> list[str]:
    evidence = row.evidence
    stats = row.stats.stats

    def rate(success: int, valid: int) -> str:
        return _percent_value(success / valid * 100 if valid else None)

    return [
        _md(request.device_names.get(evidence.device_id, evidence.device_id)),
        _md(evidence.client_type),
        f"#{evidence.index} {_md(evidence.mac)}",
        _md(evidence.mount_id),
        f"{_iso(evidence.observable_start)} 至 {_iso(evidence.observable_end)}",
        str(evidence.sample_count),
        _percent_value(evidence.online_samples / evidence.sample_count * 100)
        if evidence.sample_count
        else "—",
        rate(stats.dut.success, stats.dut.valid),
        rate(stats.wan.success, stats.wan.valid),
        rate(stats.dns_ok, stats.dns_valid),
        rate(stats.http_reachable, stats.http_valid),
        _value_unit(stats.dut.success_rtt.average, "ms"),
        _value_unit(stats.wan.success_rtt.average, "ms"),
        _percent_value(
            stats.dut.loss.average * 100 if stats.dut.loss.average is not None else None
        ),
        _percent_value(
            stats.wan.loss.average * 100 if stats.wan.loss.average is not None else None
        ),
        _value_unit(stats.rx_mbps.average, "Mbps"),
        _value_unit(stats.tx_mbps.average, "Mbps"),
        (
            f"在线 {stats.states['online']}；无地址 {stats.states['offline']}；"
            f"未关联 {stats.states['disconnect']}；未知 {stats.states['unknown']}"
        ),
        f"{evidence.disconnect_samples}/{evidence.disconnect_count}",
        _bytes(row.stats.rx_delta) if row.stats.has_counter_pair else "—",
    ]


def _render_data_report(
    *,
    request: ReportRequest,
    window_start: float,
    window_end: float,
    client_rows: Sequence[ClientReportRow],
    historical_mounts: Sequence[tuple[dict[str, Any], MountStats]],
    attempts: Sequence[dict],
    events: Sequence[Any],
    raw_count: int,
    assigned_count: int,
    legacy_count: int,
    unassigned_count: int,
    rollup_count: int,
    legacy_groups: Mapping,
    unassigned_groups: Mapping,
    rollup_groups: Mapping,
    raw_cutoff: float,
    raw_start: float,
) -> tuple[str, str]:
    type_name = {"all": "全部", "wired": "有线", "wireless": "无线"}[request.client_type]
    scope_names = ", ".join(
        request.device_names.get(device_id, device_id) for device_id in request.device_ids
    )
    markdown = [
        "# 监控报告",
        "",
        "## 范围与覆盖",
        "",
        f"- 请求时间：{_iso(request.start)} 至 {_iso(request.end)}（左闭右开）",
        f"- 实际覆盖窗口：{_iso(window_start)} 至 {_iso(window_end)}（左闭右开）",
        f"- 作用域设备：{_md(scope_names or '—')}",
        f"- 客户端类型：{type_name}",
        (
            f"- 原始采样: {raw_count}（已归属 {assigned_count}，历史 {legacy_count}，"
            f"未归属 {unassigned_count}）"
        ),
        f"- 挂载数: {len(client_rows) + len(historical_mounts)}",
        f"- 原始采样自 {_iso(raw_start)} 起",
        "- 图表版报告：同目录 HTML 文件。",
        "",
        "## 关键指标",
        "",
    ]
    details = []
    readouts = _aggregate_readouts(client_rows)
    readout_rows = [[label, value] for label, value in readouts]
    markdown.extend(_table(["指标", "数值"], readout_rows))
    details.append("<h3>关键指标</h3>" + _html_table(["指标", "数值"], readout_rows))
    if not client_rows and not raw_count and not rollup_count and not attempts:
        markdown.extend(["", "暂无可用监控数据。"])
        details.append("<p>暂无可用监控数据。</p>")

    client_headers = [
        "设备",
        "类型",
        "编号/MAC",
        "挂载ID",
        "观察时段",
        "样本数",
        "在线比例",
        "DUT 网关成功率",
        "WAN 公网成功率",
        "DNS 成功率",
        "HTTP 可达率",
        "DUT RTT",
        "WAN RTT",
        "DUT 丢包率",
        "WAN 丢包率",
        "接收速率",
        "发送速率",
        "状态分布",
        "断开样本/次数",
        "接口 RX 增量",
    ]
    client_table_rows = [_client_metric_values(row, request) for row in client_rows]
    markdown.extend(["", "## 客户端指标", ""])
    markdown.extend(_table(client_headers, client_table_rows))
    details.append("<h3>客户端指标</h3>" + _html_table(client_headers, client_table_rows))

    event_rows = [[_iso(event.at), _md(event.text)] for event in events]
    markdown.extend(["", "## 数据事件", ""])
    markdown.extend(_table(["时间", "事件"], event_rows))
    details.append("<h3>数据事件</h3>" + _html_table(["时间", "事件"], event_rows))

    mount_headers = [
        "挂载ID",
        "设备",
        "客户端",
        "SSID/VLAN",
        "观察时段",
        "开始来源",
        "结束来源",
        "结束状态",
        "样本数",
        "主要 IP",
        "采样空档",
        "计数器空档",
    ]
    mount_table_rows = []
    for row in client_rows:
        major_ip = row.stats.stats.ips.most_common(1)[0][0] if row.stats.stats.ips else "—"
        ended_text, end_source, end_status = _mount_boundary(row.mount, window_end)
        identity = (
            f"SSID {_md(row.mount.get('ssid') or '—')}；射频 {_md(row.mount.get('radio') or '—')}"
            if row.evidence.client_type == "wireless"
            else f"VLAN {_md(row.mount.get('vlan_id') or '—')}"
        )
        mount_table_rows.append(
            [
                _md(row.evidence.mount_id),
                _md(request.device_names.get(row.evidence.device_id, row.evidence.device_id)),
                f"{_md(row.evidence.client_type)} #{row.evidence.index} {_md(row.evidence.mac)}",
                identity,
                f"{_iso(row.evidence.observable_start)} 至 {ended_text}",
                _md(_source_label(row.mount.get("start_source"))),
                end_source,
                end_status,
                str(row.evidence.sample_count),
                _md(major_ip),
                str(row.stats.sample_gaps),
                str(row.stats.counter_gaps),
            ]
        )
    markdown.extend(["", "## 挂载观察", ""])
    markdown.extend(_table(mount_headers, mount_table_rows))
    details.append("<h3>挂载观察</h3>" + _html_table(mount_headers, mount_table_rows))

    history_headers = ["类别", "设备", "客户端", "样本/分钟", "观察时段", "观测IP"]
    history_rows = []
    for kind, groups in (
        ("历史证据", legacy_groups),
        ("未归属证据", unassigned_groups),
        ("历史客户端分钟", rollup_groups),
    ):
        for key in sorted(groups):
            group = groups[key]
            start = getattr(group, "first_observed", getattr(group, "first_minute", None))
            end = getattr(group, "last_observed", getattr(group, "last_minute", None))
            count = getattr(group, "sample_count", getattr(group, "minute_count", 0))
            ips = ", ".join(f"{ip}×{value}" for ip, value in sorted(group.stats.ips.items()))
            history_rows.append(
                [
                    kind,
                    _md(request.device_names.get(group.device_id, group.device_id)),
                    f"{_md(group.client_type)} #{group.index} {_md(group.mac or '—')}",
                    str(count),
                    f"{_iso(start)} 至 {_iso(end)}",
                    _md(ips or "—"),
                ]
            )
    markdown.extend(["", "## 历史与未归属证据", ""])
    markdown.extend(_table(history_headers, history_rows))
    details.append("<h3>历史与未归属证据</h3>" + _html_table(history_headers, history_rows))

    excluded_headers = [
        "挂载ID",
        "设备",
        "客户端",
        "观察时段",
        "来源",
        "样本数",
        "主要 IP",
        "采样空档",
        "计数器空档",
        "关联/DHCP",
        "DUT",
        "WAN",
        "DNS/HTTP",
        "证据类型",
    ]
    excluded_rows = []
    historical_business: dict[str, list[BusinessEvidence]] = {}
    for attempt in attempts:
        row = attempt["row"]
        mount_id = str(row.get("mount_id") or "")
        if not mount_id:
            continue
        historical_business.setdefault(mount_id, []).append(
            BusinessEvidence(
                attempt_id=str(row["attempt_id"]),
                status=str(attempt["status"]),
                exit_code=_int_or_none(row.get("exit_code")),
                observed_at=float(row["observed_at"]),
                finished_at=_float_or_none(row.get("finished_at")),
                rx_bytes_delta=_int_or_none(attempt.get("rx_value")),
                confirmed=bool(attempt["confirmed"]),
                clipped=bool(attempt["clipped"]),
                late_observation=bool(attempt["late_observation"]),
                late_confirmation=bool(attempt["late_confirmation"]),
                rx_suppressed=bool(attempt.get("rx_suppressed")),
            )
        )
    for mount, stats in historical_mounts:
        mount_id = str(mount["mount_id"])
        device_name = request.device_names.get(str(mount["device_id"]), str(mount["device_id"]))
        association = (
            f"在线 {stats.stats.online_with_ip}/{stats.raw_count}；"
            f"未关联 {stats.stats.states['disconnect']}；断开次数 {stats.disconnects}"
        )
        wan_text = (
            _probe_metric_text("WAN", stats.stats.wan)
            if request.probe_targets.wan
            else f"WAN 不适用；实测 {stats.stats.wan.success}/{stats.stats.wan.valid}"
        )
        dns_text = (
            f"DNS 成功率 {stats.stats.dns_ok}/{stats.stats.dns_valid}"
            if request.probe_targets.dns
            else f"DNS 不适用；实测 {stats.stats.dns_ok}/{stats.stats.dns_valid}"
        )
        http_text = (
            f"HTTP 可达率 {stats.stats.http_reachable}/{stats.stats.http_valid}"
            if request.probe_targets.http_url
            else f"HTTP 不适用；实测 {stats.stats.http_reachable}/{stats.stats.http_valid}"
        )
        excluded_rows.append(
            [
                _md(mount_id),
                _md(device_name),
                f"{_md(mount['client_type'])} #{mount['index']} {_md(mount['mac'])}",
                (
                    f"{_iso(float(mount['started_at']))} 至 "
                    f"{_iso(_float_or_none(mount.get('ended_at')))}"
                ),
                _md(_source_label(mount.get("start_source"))),
                str(stats.raw_count),
                _md(stats.stats.ips.most_common(1)[0][0] if stats.stats.ips else "—"),
                str(stats.sample_gaps),
                str(stats.counter_gaps),
                _md(association),
                _md(_probe_metric_text("DUT", stats.stats.dut)),
                _md(wan_text),
                _md(f"{dns_text}；{http_text}"),
                (
                    "精确归属（已纳入趋势）"
                    if mount.get("start_source") in ("created", "discovered")
                    else "历史证据"
                ),
            ]
        )
    markdown.extend(["", "## 其他挂载证据", ""])
    markdown.extend(_table(excluded_headers, excluded_rows))
    details.append("<h3>其他挂载证据</h3>" + _html_table(excluded_headers, excluded_rows))

    business_headers = [
        "尝试ID",
        "挂载ID",
        "客户端",
        "状态",
        "覆盖",
        "退出码",
        "接口 RX 增量",
        "时间说明",
    ]
    business_rows = []
    for attempt in attempts:
        row = attempt["row"]
        rx_value = attempt.get("rx_value")
        finished_at = _float_or_none(row.get("finished_at"))
        status = _neutral_status(str(attempt["status"]))
        if attempt["late_observation"]:
            if finished_at is not None and finished_at > window_end:
                time_note = f"截止后确认：{_iso(finished_at)}"
            else:
                time_note = "截止后才观测到结果"
            time_note += "；" + (
                "RX 截止后观测未纳入" if attempt.get("rx_suppressed") else "截止时 RX 未确认"
            )
        elif attempt["late_confirmation"] and finished_at is not None:
            time_note = f"截止后确认：{_iso(finished_at)}"
        elif (
            row["status"] == "success"
            and not attempt["late_observation"]
            and not attempt["late_confirmation"]
            and (row.get("exit_code") is None or rx_value is None)
        ):
            time_note = "缺少退出码或已观测 RX 增量"
        elif attempt["clipped"]:
            time_note = "业务尝试被窗口裁切"
        elif not attempt["confirmed"]:
            time_note = "结果尚未确认"
        elif finished_at is not None:
            time_note = f"确认于 {_iso(finished_at)}"
        else:
            time_note = "—"
        exit_code = _int_or_none(row.get("exit_code")) if attempt["confirmed"] else None
        business_rows.append(
            [
                _md(row["attempt_id"]),
                _md(row.get("mount_id") or "—"),
                f"{_md(row['client_type'])} #{row['index']} {_md(row['mac'])}",
                status,
                "窗口裁切" if attempt["clipped"] else "完整窗口",
                str(exit_code) if exit_code is not None else "未确认",
                _bytes(rx_value) if rx_value is not None else "—",
                time_note,
            ]
        )
    markdown.extend(["", "## 业务证据", ""])
    markdown.extend(_table(business_headers, business_rows))
    details.append("<h3>业务证据</h3>" + _html_table(business_headers, business_rows))

    summary_headers = ["项目", "数值"]
    summary_rows = [
        ["保留分界", _iso(raw_cutoff)],
        ["原始采样自", f"{_iso(raw_start)} 起"],
        ["历史原始样本观察时段", _groups_time_span(legacy_groups)],
        ["未归属原始样本观察时段", _groups_time_span(unassigned_groups)],
        ["历史客户端分钟", str(rollup_count)],
        ["历史分钟观察时段", _groups_time_span(rollup_groups)],
        [
            "历史分钟覆盖",
            "部分历史分钟已省略：历史汇总只取完整落在报告窗口内的分钟。"
            if window_start % 60 != 0 or window_end % 60 != 0
            else "报告窗口内的历史分钟均为完整分钟。",
        ],
    ]
    markdown.extend(["", "## 证据摘要", ""])
    markdown.extend(_table(summary_headers, summary_rows))
    details.append("<h3>证据摘要</h3>" + _html_table(summary_headers, summary_rows))
    markdown.append("")
    return "\n".join(markdown), "\n".join(details)


def _build_report(
    conn: sqlite3.Connection,
    request: ReportRequest,
    cancelled: Callable[[], bool],
) -> ReportBuild:
    if cancelled():
        raise JobCancelledError()
    window_start = max(request.start, request.accepted_at - 30 * 86400.0)
    window_end = min(request.end, request.accepted_at)
    if not window_start < window_end:
        raise ValueError("invalid_report_range")
    bucket_s = _bucket_size(window_start, window_end)
    ids = list(request.device_ids)
    placeholders = ", ".join("?" for _ in ids)
    client_sql, client_params = _client_filter(request.client_type)

    mount_rows: list[dict] = []
    mounts_by_id: dict[str, dict] = {}
    if ids:
        mount_sql = (
            'SELECT mount_id, device_id, client_type, "index", mac, started_at, start_source, '
            "last_confirmed_at, ended_at, end_source, radio, ssid, bssid, vlan_id "
            f"FROM client_mounts WHERE device_id IN ({placeholders}) {client_sql} "
            "AND started_at < ? AND (ended_at IS NULL OR ended_at > ?) "
            'ORDER BY device_id, client_type, "index", started_at, mac, mount_id'
        )
        cursor = conn.execute(mount_sql, (*ids, *client_params, window_end, window_start))
        while True:
            batch = cursor.fetchmany(EXPORT_CHUNK_SIZE)
            if not batch:
                break
            for row in batch:
                item = dict(row)
                observable_start = max(float(item["started_at"]), window_start)
                ended_at = _float_or_none(item["ended_at"])
                observable_end = window_end if ended_at is None else min(ended_at, window_end)
                if observable_start >= observable_end:
                    continue
                mount_rows.append(item)
                mounts_by_id[str(item["mount_id"])] = item
            if cancelled():
                raise JobCancelledError()
    mount_stats = {
        str(item["mount_id"]): MountStats(
            item,
            max(float(item["started_at"]), window_start),
            window_end if item["ended_at"] is None else min(float(item["ended_at"]), window_end),
        )
        for item in mount_rows
    }

    raw_cutoff = request.accepted_at - RAW_RETENTION_S
    raw_start = raw_cutoff if raw_cutoff % 60 == 0 else (math.floor(raw_cutoff / 60) + 1) * 60.0
    history_end = min(window_end, raw_start)
    rollup_start = math.ceil(window_start / 60.0) * 60.0
    raw_count = 0
    legacy_count = 0
    unassigned_count = 0
    assigned_count = 0
    legacy_groups: dict[tuple[str, str, int, str], ObservationGroup] = {}
    unassigned_groups: dict[tuple[str, str, int, str], ObservationGroup] = {}
    rollup_groups: dict[tuple[str, str, int, str], RollupGroup] = {}
    rollup_count = 0
    trend_rows: list[dict[str, Any]] = []
    if ids and rollup_start + 60 <= history_end and rollup_start + 60 <= window_end:
        rollup_sql = (
            'SELECT "ts", device_id, device_name, client_type, "index", iface, mac, state, '
            "tx_rate, rx_rate, rssi, ip, ping_dut_rtt, ping_dut_loss, ping_wan_rtt, "
            "ping_wan_loss, dns_ok, dns_ms, http_code, http_ms, rx_bps, tx_bps, rx_bytes, "
            "tx_bytes FROM samples_1m "
            f'WHERE device_id IN ({placeholders}) AND "ts" >= ? AND "ts" + 60 <= ? '
            f'AND "ts" + 60 <= ?{client_sql} '
            'ORDER BY device_id, client_type, "index", mac, "ts"'
        )
        cursor = conn.execute(
            rollup_sql,
            (*ids, rollup_start, window_end, history_end, *client_params),
        )
        while True:
            batch = cursor.fetchmany(EXPORT_CHUNK_SIZE)
            if not batch:
                break
            for raw_row in batch:
                row = dict(raw_row)
                trend_rows.append(row)
                rollup_count += 1
                key = (
                    str(row["device_id"]),
                    str(row["client_type"]),
                    int(row["index"]),
                    normalize_mac(row.get("mac")),
                )
                group = rollup_groups.setdefault(key, RollupGroup(*key))
                bucket_start = math.floor(float(row["ts"]) / bucket_s) * bucket_s
                group.add_minute(row, bucket_start)
            if cancelled():
                raise JobCancelledError()

    selected_columns = ", ".join(f'samples."{name}"' for name in SAMPLE_COLUMNS)
    if ids:
        raw_sql = (
            f"SELECT {selected_columns}, samples.report_mount_id, samples.report_observed_at, "
            "samples.rowid AS report_rowid FROM samples "
            f'WHERE device_id IN ({placeholders}) AND samples."ts" >= ? '
            'AND COALESCE(samples.report_observed_at, samples."ts") >= ? '
            'AND COALESCE(samples.report_observed_at, samples."ts") < ? '
            f'AND samples."ts" <= ?{client_sql} '
            'ORDER BY device_id, client_type, "index", mac, '
            'COALESCE(samples.report_observed_at, samples."ts"), samples."ts", samples.rowid'
        )
        cursor = conn.execute(
            raw_sql,
            (*ids, raw_start, window_start, window_end, request.accepted_at, *client_params),
        )
        while True:
            batch = cursor.fetchmany(EXPORT_CHUNK_SIZE)
            if not batch:
                break
            for raw_row in batch:
                row = dict(raw_row)
                trend_rows.append(row)
                observed_at = _float_or_none(row.get("report_observed_at"))
                is_legacy = observed_at is None
                observed_at = float(row["ts"]) if is_legacy else observed_at
                assert observed_at is not None
                raw_count += 1
                bucket_start = math.floor(observed_at / bucket_s) * bucket_s
                marker = row.get("report_mount_id")
                mount = None if marker is None else mounts_by_id.get(str(marker))
                if (
                    not is_legacy
                    and mount is not None
                    and _mount_identity_matches(row, mount, observed_at)
                ):
                    mount_stats[str(mount["mount_id"])].add_sample(
                        row, observed_at, bucket_start, request.expected_interval_s
                    )
                    assigned_count += 1
                else:
                    key = (
                        str(row["device_id"]),
                        str(row["client_type"]),
                        int(row["index"]),
                        normalize_mac(row.get("mac")),
                    )
                    groups = legacy_groups if is_legacy else unassigned_groups
                    group = groups.setdefault(key, ObservationGroup(*key))
                    group.add_sample(row, observed_at, bucket_start, request.expected_interval_s)
                    if is_legacy:
                        legacy_count += 1
                    else:
                        unassigned_count += 1
            if cancelled():
                raise JobCancelledError()

    attempts: list[dict] = []
    if ids:
        attempt_sql = (
            'SELECT attempt_id, run_id, device_id, client_type, "index", mac, mount_id, '
            "business_type, target_host, rate_mbps, queued_at, started_at, finished_at, "
            "observed_at, status, exit_code, rx_bytes_delta FROM business_attempts "
            f"WHERE device_id IN ({placeholders}){client_sql} "
            'ORDER BY device_id, client_type, "index", queued_at, attempt_id'
        )
        cursor = conn.execute(attempt_sql, (*ids, *client_params))
        while True:
            batch = cursor.fetchmany(EXPORT_CHUNK_SIZE)
            if not batch:
                break
            for raw_row in batch:
                view = _business_view(dict(raw_row), window_start, window_end)
                if view is not None:
                    attempts.append(view)
            if cancelled():
                raise JobCancelledError()

    selected_mounts = select_verdict_mounts(
        mount_rows,
        range_mode=request.range_mode,
        start=window_start,
        end=window_end,
    )
    selected_mount_ids = {str(mount["mount_id"]) for mount in selected_mounts}
    historical_mounts = [
        (mount, mount_stats[str(mount["mount_id"])])
        for mount in mount_rows
        if str(mount["mount_id"]) not in selected_mount_ids
    ]
    business_by_mount: dict[str, list[BusinessEvidence]] = {}
    for attempt in attempts:
        row = attempt["row"]
        mount_id = str(row.get("mount_id") or "")
        if not mount_id:
            continue
        business_by_mount.setdefault(mount_id, []).append(
            BusinessEvidence(
                attempt_id=str(row["attempt_id"]),
                status=str(row["status"]),
                exit_code=_int_or_none(row.get("exit_code")),
                observed_at=float(row["observed_at"]),
                finished_at=_float_or_none(row.get("finished_at")),
                rx_bytes_delta=_int_or_none(attempt.get("rx_value")),
                confirmed=bool(attempt["confirmed"]),
                clipped=bool(attempt["clipped"]),
                late_observation=bool(attempt["late_observation"]),
                late_confirmation=bool(attempt["late_confirmation"]),
                rx_suppressed=bool(attempt.get("rx_suppressed")),
            )
        )
    clients_by_device: dict[str, list[DutClientResult]] = {device_id: [] for device_id in ids}
    client_report_rows: list[ClientReportRow] = []
    for mount in selected_mounts:
        mount_id = str(mount["mount_id"])
        stats = mount_stats[mount_id]
        evidence = build_client_evidence(
            mount,
            stats,
            business_by_mount.get(mount_id, ()),
            request,
            stats.observable_start,
            stats.observable_end,
        )
        verdict = evaluate_client(evidence)
        client_report_rows.append(ClientReportRow(mount, stats, evidence, verdict))
        clients_by_device.setdefault(str(mount["device_id"]), []).append(
            DutClientResult(evidence.label, verdict)
        )
    dut_verdicts = tuple(
        evaluate_dut(
            device_id,
            request.device_names.get(device_id, device_id),
            clients_by_device.get(device_id, ()),
        )
        for device_id in ids
    )
    passed_clients = sum(verdict.passed for verdict in dut_verdicts)
    failed_clients = sum(verdict.failed for verdict in dut_verdicts)
    inconclusive_clients = sum(verdict.inconclusive for verdict in dut_verdicts)
    if not dut_verdicts:
        report_verdict = "inconclusive"
    elif any(verdict.status == "fail" for verdict in dut_verdicts):
        report_verdict = "fail"
    elif any(verdict.status == "inconclusive" for verdict in dut_verdicts):
        report_verdict = "inconclusive"
    else:
        report_verdict = "pass"

    validated_trend_rows = []
    for row in trend_rows:
        validated = dict(row)
        stats = mount_stats.get(str(row.get("report_mount_id") or ""))
        if stats is not None:
            observed_at = _float_or_none(row.get("report_observed_at"))
            observed_at = float(row["ts"]) if observed_at is None else observed_at
            rate_valid = stats.rate_validity.get((str(row.get("iface") or ""), observed_at), False)
            if not rate_valid:
                validated["rx_bps"] = None
                validated["tx_bps"] = None
        validated_trend_rows.append(validated)
    trend_data = build_trend_report(
        validated_trend_rows,
        [
            dict(
                mount,
                device_name=request.device_names.get(
                    str(mount.get("device_id") or ""), str(mount.get("device_id") or "")
                ),
            )
            for mount in mount_rows
        ],
        window_start=window_start,
        window_end=window_end,
        expected_interval_s=request.expected_interval_s,
        device_ids=request.device_ids,
        device_names=request.device_names,
    )
    data_events = list(trend_data.events)
    for mount_id, stats in mount_stats.items():
        mount = stats.mount
        if mount.get("ended_at") is None or float(mount["ended_at"]) > window_end:
            data_events.append(
                ChartEvent(
                    max(stats.observable_start, window_start),
                    "mount_unconfirmed",
                    "挂载尚未确认结束",
                    str(mount.get("device_id") or ""),
                    mount_id,
                )
            )
        for gap_start, gap_end in stats.gap_intervals:
            data_events.append(
                ChartEvent(
                    gap_end,
                    "sample_gap",
                    f"采样空档：{_iso(gap_start)} 至 {_iso(gap_end)}",
                    str(mount.get("device_id") or ""),
                    mount_id,
                )
            )
    for attempt in attempts:
        row = attempt["row"]
        attempt_id = str(row["attempt_id"])
        device_id = str(row["device_id"])
        mount_id = str(row.get("mount_id") or "") or None
        for value, text in (
            (row.get("queued_at"), f"业务排队 {attempt_id}"),
            (row.get("started_at"), f"业务开始 {attempt_id}"),
            (row.get("finished_at"), f"业务结束 {attempt_id}"),
        ):
            timestamp = _float_or_none(value)
            if timestamp is not None and window_start <= timestamp < window_end:
                data_events.append(ChartEvent(timestamp, "business", text, device_id, mount_id))
        if not attempt["confirmed"]:
            observed_at = _float_or_none(row.get("observed_at"))
            if observed_at is not None and window_start <= observed_at < window_end:
                data_events.append(
                    ChartEvent(
                        observed_at,
                        "business_unconfirmed",
                        f"业务尚未确认 {attempt_id}",
                        device_id,
                        mount_id,
                    )
                )
    trend_data = replace(trend_data, events=tuple(sorted(data_events, key=lambda event: event.at)))
    markdown, details_html = _render_data_report(
        request=request,
        window_start=window_start,
        window_end=window_end,
        client_rows=client_report_rows,
        historical_mounts=historical_mounts,
        attempts=attempts,
        events=trend_data.events,
        raw_count=raw_count,
        assigned_count=assigned_count,
        legacy_count=legacy_count,
        unassigned_count=unassigned_count,
        rollup_count=rollup_count,
        legacy_groups=legacy_groups,
        unassigned_groups=unassigned_groups,
        rollup_groups=rollup_groups,
        raw_cutoff=raw_cutoff,
        raw_start=raw_start,
    )
    readout_rows = list(client_report_rows)
    for mount, stats in historical_mounts:
        mount_id = str(mount["mount_id"])
        evidence = build_client_evidence(
            mount,
            stats,
            business_by_mount.get(mount_id, ()),
            request,
            stats.observable_start,
            stats.observable_end,
        )
        readout_rows.append(ClientReportRow(mount, stats, evidence, evaluate_client(evidence)))
    readouts = _aggregate_readouts(readout_rows)
    scope_names = ", ".join(
        request.device_names.get(device_id, device_id) for device_id in request.device_ids
    )
    type_name = {"all": "全部", "wired": "有线", "wireless": "无线"}[request.client_type]
    html = render_html_report(
        title="监控报告",
        metadata_html=(
            f"请求时间 {_iso(request.start)} 至 {_iso(request.end)} · "
            f"实际覆盖 {_iso(window_start)} 至 {_iso(window_end)} · "
            f"{escape(scope_names or '—')} · {type_name} · "
            f"挂载 {len(client_report_rows) + len(historical_mounts)} · 原始采样 {raw_count}"
        ),
        readouts=readouts,
        trend_data=trend_data,
        details_html=details_html,
        markdown_filename="同目录 Markdown 证据文件",
    )
    return ReportBuild(
        markdown=_neutralize_text(markdown),
        html=_neutralize_text(html),
        trend_data=trend_data,
        readouts=tuple({"label": label, "value": value} for label, value in readouts),
        dut_verdicts=dut_verdicts,
        mounts=len(mount_stats),
        raw_samples=raw_count,
        rollup_rows=rollup_count,
        attempts=len(attempts),
        report_from=window_start,
        report_to=window_end,
        verdict=report_verdict,
        passed_clients=passed_clients,
        failed_clients=failed_clients,
        inconclusive_clients=inconclusive_clients,
    )


def _reserve_destination(directory: Path, attempt: int = 0) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    suffix = uuid4().hex[:8] + (f"-{attempt}" if attempt else "")
    while True:
        candidate = directory / f"fleet-monitor-report-{stamp}-{suffix}.md"
        if not candidate.exists():
            return candidate
        suffix = uuid4().hex[:8] + (f"-{attempt}" if attempt else "")


def _reserve_destination_pair(directory: Path) -> tuple[Path, Path, Path]:
    for attempt in range(1000):
        markdown = _reserve_destination(directory, attempt)
        html = markdown.with_suffix(".html")
        lock = directory / f".{markdown.stem}.lock"
        if html.exists():
            continue
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        os.close(descriptor)
        return markdown, html, lock
    raise RuntimeError("unable to allocate report destination")


def _open_text(path: Path):
    return path.open("w", encoding="utf-8", newline="\n")


def write_monitor_report(
    store: MonitorStore,
    request: ReportRequest,
    directory: Path,
    *,
    cancelled: Callable[[], bool],
) -> ReportResult:
    """Generate and atomically publish one report from a single read snapshot."""
    if cancelled():
        raise JobCancelledError()
    target_directory = Path(directory).resolve()
    target_directory.mkdir(parents=True, exist_ok=True)
    destination: Path | None = None
    html_destination: Path | None = None
    temporary_path: Path | None = None
    html_temporary_path: Path | None = None
    lock_path: Path | None = None
    published_all = False
    try:
        destination, html_destination, lock_path = _reserve_destination_pair(target_directory)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".fleet-monitor-report-", suffix=".md.tmp", dir=target_directory
        )
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        descriptor, html_temporary_name = tempfile.mkstemp(
            prefix=".fleet-monitor-report-", suffix=".html.tmp", dir=target_directory
        )
        os.close(descriptor)
        html_temporary_path = Path(html_temporary_name)
        with store.report_snapshot() as conn:
            build = _build_report(conn, request, cancelled)
        if cancelled():
            raise JobCancelledError()
        with _open_text(temporary_path) as output:
            output.write(build.markdown)
            output.flush()
        with _open_text(html_temporary_path) as output:
            output.write(build.html)
            output.flush()
        if cancelled():
            raise JobCancelledError()
        os.replace(html_temporary_path, html_destination)
        if cancelled():
            raise JobCancelledError()
        os.replace(temporary_path, destination)
        if cancelled():
            raise JobCancelledError()
        published_all = True
        return ReportResult(
            path=str(destination),
            html_path=str(html_destination),
            readouts=build.readouts,
            mounts=build.mounts,
            raw_samples=build.raw_samples,
            rollup_rows=build.rollup_rows,
            attempts=build.attempts,
            report_from=build.report_from,
            report_to=build.report_to,
            verdict=build.verdict,
            passed_clients=build.passed_clients,
            failed_clients=build.failed_clients,
            inconclusive_clients=build.inconclusive_clients,
            dut_verdicts=tuple(
                {
                    "device_id": verdict.device_id,
                    "device_name": verdict.device_name,
                    "status": verdict.status,
                    "passed": verdict.passed,
                    "failed": verdict.failed,
                    "inconclusive": verdict.inconclusive,
                }
                for verdict in build.dut_verdicts
            ),
        )
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
        if html_temporary_path is not None and html_temporary_path.exists():
            html_temporary_path.unlink()
        if lock_path is not None and lock_path.exists():
            lock_path.unlink()
        if not published_all:
            for path in (destination, html_destination):
                if path is not None and path.exists():
                    path.unlink()
