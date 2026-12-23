"""Read-only lifetime monitoring reports rendered as UTF-8 Markdown."""

from __future__ import annotations

import math
import os
import re
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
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
from bpi_vif_manager.webapp.report_model import normalize_mac, normalize_target_host
from bpi_vif_manager.webapp.report_verdict import (
    BusinessEvidence,
    ClientEvidence,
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


@dataclass(frozen=True)
class ReportBuild:
    markdown: str
    dut_verdicts: tuple[DutVerdict, ...]
    mounts: int
    raw_samples: int
    rollup_rows: int
    attempts: int
    report_from: float
    report_to: float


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
    text = str(value if value is not None else "—")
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
        _source_label(mount.get("end_source")),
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
    last_counter_iface: str | None = None
    rx_delta: int = 0
    tx_delta: int = 0
    has_counter_pair: bool = False
    counter_gaps: int = 0
    sample_gaps: int = 0

    def add_sample(
        self, row: dict, observed_at: float, bucket_start: float, interval: float
    ) -> None:
        self.raw_count += 1
        previous_sample_at = self.last_sample
        if self.last_sample is not None and observed_at - self.last_sample > 2 * interval:
            self.sample_gaps += 1
        self.first_sample = (
            observed_at if self.first_sample is None else min(self.first_sample, observed_at)
        )
        self.last_sample = (
            observed_at if self.last_sample is None else max(self.last_sample, observed_at)
        )
        state = str(row.get("state") or "").strip().lower()
        valid_state = state if state in _STATE_NAMES else None
        if valid_state is None:
            self.last_state = None
            self.last_state_at = None
        else:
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
    label = f"{mount['client_type']} #{mount['index']} {mount['mac']}"
    states = stats.stats.states
    return ClientEvidence(
        mount_id=mount_id,
        label=label,
        device_id=str(mount["device_id"]),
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
    clipped = (
        queued_at < window_start
        or (finished_at is not None and finished_at > window_end)
        or (finished_at is None and observed_at > window_end)
    )
    status = str(row["status"])
    confirmed = status in _TERMINAL and finished_at is not None and finished_at <= window_end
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
        "status": visible_status,
        "exit_code": exit_code,
        "observed_at": visible_observed,
        "started_at": visible_started,
        "rx_value": rx_value,
        "rx_suppressed": row.get("rx_bytes_delta") is not None and observed_at > window_end,
        "partial": clipped or not confirmed,
    }


def _build_report(
    conn: sqlite3.Connection,
    request: ReportRequest,
    cancelled: Callable[[], bool],
) -> tuple[str, dict[str, Any]]:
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
            )
        )
    clients_by_device: dict[str, list[DutClientResult]] = {device_id: [] for device_id in ids}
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

    lines: list[str] = ["# 客户端挂载监控报告", "", "## 范围与覆盖", ""]
    names = [
        f"{_md(device_id)}（{_md(request.device_names.get(device_id, device_id))}）"
        for device_id in ids
    ]
    type_name = {"all": "全部", "wired": "有线", "wireless": "无线"}[request.client_type]
    lines.extend(
        [
            f"- 请求时间：{_iso(request.start)} 至 {_iso(request.end)}（左闭右开）",
            f"- 实际覆盖窗口：{_iso(window_start)} 至 {_iso(window_end)}（左闭右开）",
            f"- 接受时间：{_iso(request.accepted_at)}",
            f"- 作用域设备：{', '.join(names) if names else '—'}",
            f"- 客户端类型：{type_name}",
            (
                f"- 原始采样: {raw_count}（已归属 {assigned_count}，"
                f"历史 {legacy_count}，未归属 {unassigned_count}）"
            ),
            f"- 历史客户端分钟: {rollup_count}",
            f"- 业务尝试: {len(attempts)}",
            f"- 挂载数: {len(mount_stats)}",
            (
                f"- 采样间隔：{_number(request.expected_interval_s)} s；"
                "超过两个间隔的空档不推断断开或流量增量。"
            ),
            (
                f"- 保留分界：{_iso(raw_cutoff)}；所在分钟使用历史汇总，"
                f"原始采样自 {_iso(raw_start)} 起。"
            ),
        ]
    )
    if window_start % 60 != 0 or window_end % 60 != 0:
        lines.append("- 部分历史分钟已省略：历史汇总只取完整落在报告窗口内的分钟。")
    else:
        lines.append("- 报告窗口内的历史分钟均为完整分钟。")
    lines.extend(["- 报告时间统一为 UTC；历史汇总不参与精确挂载归属、断开次数或字节增量。", ""])
    if not mount_stats and not raw_count and not rollup_count and not attempts:
        lines.extend(["暂无可用监控数据。", ""])

    lines.extend(["## 客户端挂载概览", ""])
    overview_rows = []
    for mount_id, item in mounts_by_id.items():
        stats = mount_stats[mount_id]
        mount = item
        visible_last_confirmed = (
            _iso(float(mount["last_confirmed_at"]))
            if float(mount["last_confirmed_at"]) <= window_end
            else "—（截止后确认）"
        )
        ended_text, end_source, end_status = _mount_boundary(mount, window_end)
        major_ip = stats.stats.ips.most_common(1)[0][0] if stats.stats.ips else "—"
        device_name = request.device_names.get(str(mount["device_id"]), str(mount["device_id"]))
        overview_rows.append(
            [
                _md(device_name),
                _md(mount["client_type"]),
                _md(mount["index"]),
                _md(mount["mac"]),
                _md(_iso(float(mount["started_at"]))),
                _md(_source_label(mount.get("start_source"))),
                _md(visible_last_confirmed),
                _md(ended_text),
                _md(end_source),
                _md(end_status),
                _md(_number(stats.observable_end - stats.observable_start) + " s"),
                str(stats.raw_count),
                _md(major_ip),
            ]
        )
    lines.extend(
        _table(
            [
                "设备",
                "类型",
                "编号",
                "MAC",
                "开始观察时间",
                "开始来源",
                "最后确认",
                "结束观察时间",
                "结束来源",
                "结束状态",
                "可观察时长",
                "样本量",
                "主要IP",
            ],
            overview_rows,
        )
    )
    lines.append("")

    lines.extend(["## 每次挂载明细", ""])
    for mount_id, item in mounts_by_id.items():
        stats = mount_stats[mount_id]
        mount = item
        device_name = request.device_names.get(str(mount["device_id"]), str(mount["device_id"]))
        vlan = mount.get("vlan_id") if mount.get("vlan_id") is not None else "—"
        http_codes = (
            ", ".join(f"{code}×{count}" for code, count in sorted(stats.stats.http_codes.items()))
            or "—"
        )
        observed_ips = (
            ", ".join(f"{ip}×{count}" for ip, count in sorted(stats.stats.ips.items())) or "—"
        )
        ended_text, end_source, end_status = _mount_boundary(mount, window_end)
        lines.append(
            f"### {_md(device_name)} · {_md(mount['client_type'])} · "
            f"#{_md(mount['index'])} · {_md(mount['mac'])} · {_md(mount_id)}"
        )
        lines.extend(
            [
                "",
                f"- 原始样本数: {stats.raw_count}",
                (
                    f"- 开始观察时间: {_md(_iso(float(mount['started_at'])))}；"
                    f"开始来源: {_md(_source_label(mount.get('start_source')))}"
                ),
                (
                    f"- 结束观察时间: {_md(ended_text)}；"
                    f"结束来源: {_md(end_source)}；结束状态: {_md(end_status)}"
                ),
                (
                    f"- SSID: {_md(mount.get('ssid') or '—')}；"
                    f"射频: {_md(mount.get('radio') or '—')}；"
                    f"BSSID: {_md(mount.get('bssid') or '—')}；VLAN: {_md(vlan)}"
                ),
                (
                    f"- 状态：在线 {stats.stats.states['online']}；"
                    f"已关联无地址 {stats.stats.states['offline']}；"
                    f"未关联 {stats.stats.states['disconnect']}；"
                    f"未知 {stats.stats.states['unknown']}"
                ),
                f"- {_probe_text('DUT', stats.stats.dut)}",
                f"- {_probe_text('WAN', stats.stats.wan)}",
                (
                    f"- DNS 成功 {stats.stats.dns_ok} / 有效 {stats.stats.dns_valid}；"
                    f"耗时均值 {_value_unit(stats.stats.dns_ms.average, 'ms')}"
                ),
                (
                    f"- HTTP 可达 {stats.stats.http_reachable} / "
                    f"有效 {stats.stats.http_valid}；状态码 {_md(http_codes)}；"
                    f"耗时均值 {_value_unit(stats.stats.http_ms.average, 'ms')}"
                ),
                f"- 断开次数: {stats.disconnects}",
                (
                    f"- RSSI 均值/最大值: {_value_unit(stats.stats.rssi.average, 'dBm')} / "
                    f"{_value_unit(stats.stats.rssi.maximum, 'dBm')}"
                ),
                (
                    "- 链路速率均值（收/发）: "
                    f"{_value_unit(stats.stats.rx_rate.average, 'Mbps')} / "
                    f"{_value_unit(stats.stats.tx_rate.average, 'Mbps')}"
                ),
                (
                    "- 已观测速率均值（收/发）: "
                    f"{_value_unit(stats.stats.rx_mbps.average, 'Mbps')} / "
                    f"{_value_unit(stats.stats.tx_mbps.average, 'Mbps')}"
                ),
                (
                    "- 已观测速率最大（收/发）: "
                    f"{_value_unit(stats.stats.rx_mbps.maximum, 'Mbps')} / "
                    f"{_value_unit(stats.stats.tx_mbps.maximum, 'Mbps')}"
                ),
                (
                    "- 已观测接口接收增量: "
                    f"{_bytes(stats.rx_delta if stats.has_counter_pair else None)}；"
                    "已观测接口发送增量: "
                    f"{_bytes(stats.tx_delta if stats.has_counter_pair else None)}"
                ),
                f"- 采样空档: {stats.sample_gaps}；计数器空档: {stats.counter_gaps}",
                f"- 观测 IP: {_md(observed_ips)}",
                "",
                "#### 时间分段",
                "",
            ]
        )
        bucket_rows: list[list[Any]] = []
        empty_start: float | None = None
        empty_end: float | None = None
        bucket = math.floor(stats.observable_start / bucket_s) * bucket_s
        while bucket < stats.observable_end:
            clipped_start = max(bucket, stats.observable_start)
            clipped_end = min(bucket + bucket_s, stats.observable_end)
            if bucket in stats.buckets:
                if empty_start is not None and empty_end is not None:
                    bucket_rows.append(
                        [
                            _md(f"{_iso(empty_start)} 至 {_iso(empty_end)}"),
                            "空档：无数据",
                            "—",
                            "—",
                            "—",
                            "—",
                            "—",
                            "—",
                            "—",
                        ]
                    )
                    empty_start = empty_end = None
                bucket_stats = stats.buckets[bucket]
                bucket_rows.append(
                    [
                        _md(f"{_iso(clipped_start)} 至 {_iso(clipped_end)}"),
                        *_common_metric_cells(bucket_stats),
                    ]
                )
            else:
                if empty_start is None:
                    empty_start = clipped_start
                empty_end = clipped_end
            bucket += bucket_s
        if empty_start is not None and empty_end is not None:
            bucket_rows.append(
                [
                    _md(f"{_iso(empty_start)} 至 {_iso(empty_end)}"),
                    "空档：无数据",
                    "—",
                    "—",
                    "—",
                    "—",
                    "—",
                    "—",
                    "—",
                ]
            )
        lines.extend(
            _table(
                [
                    "UTC 时间桶",
                    "样本数",
                    "DUT成功/有效",
                    "DUT丢包率",
                    "WAN成功/有效",
                    "WAN丢包率",
                    "RSSI",
                    "接收速率",
                    "发送速率",
                ],
                bucket_rows,
            )
        )
        lines.append("")

    lines.extend(["## 业务仿真记录", ""])
    attempt_rows = []
    window_rx_total = 0
    has_window_rx = False
    for view in attempts:
        row = view["row"]
        if not view["clipped"] and view["rx_value"] is not None:
            window_rx_total += int(view["rx_value"])
            has_window_rx = True
        notes: list[str] = []
        if view["clipped"]:
            notes.append("部分覆盖")
            notes.append("不计入窗口内流量合计")
        if not view["confirmed"]:
            notes.append("未确认结果")
        if view["rx_suppressed"]:
            notes.append("截止后观测值未纳入")
        rx_value = view["rx_value"]
        rx_text = _bytes(rx_value)
        if rx_value is not None and view["clipped"]:
            rx_text += "（整轮已观测）"
        attempt_rows.append(
            [
                _md(row["attempt_id"]),
                _md(row["device_id"]),
                _md(row["client_type"]),
                _md(row["index"]),
                _md(row["mac"]),
                _md(row.get("mount_id") or "未归属"),
                _md(_iso(_float_or_none(row["queued_at"]))),
                _md(_iso(view["started_at"])),
                _md(normalize_target_host(row.get("target_host")) or "—"),
                _value_unit(_float_or_none(row.get("rate_mbps")), "Mbps"),
                _md(view["status"]),
                _md(_iso(_float_or_none(row.get("finished_at"))) if view["confirmed"] else "—"),
                "—" if view["exit_code"] is None else str(view["exit_code"]),
                _md(_iso(view["observed_at"])),
                _md(rx_text),
                _md("；".join(notes) or "—"),
            ]
        )
    lines.extend(
        _table(
            [
                "尝试ID",
                "设备",
                "类型",
                "编号",
                "MAC",
                "挂载ID",
                "排队时间",
                "启动时间",
                "主机名",
                "限速",
                "结果",
                "结果确认",
                "退出码",
                "最后观察",
                "已观测接口RX增量",
                "备注",
            ],
            attempt_rows,
        )
    )
    lines.extend(
        [
            "",
            f"窗口内业务接口RX增量: {_bytes(window_rx_total if has_window_rx else None)}",
            "",
            "## 时间分段与历史观测",
            "",
            "### 历史一分钟汇总",
            "",
        ]
    )
    rollup_rows = []
    for key in sorted(rollup_groups):
        group = rollup_groups[key]
        device_name = request.device_names.get(
            group.device_id, group.device_name or group.device_id
        )
        rollup_rows.append(
            [
                _md(device_name),
                _md(group.client_type),
                _md(group.index),
                _md(group.mac or "—"),
                str(group.minute_count),
                _md(f"{_iso(group.first_minute)} 至 {_iso((group.last_minute or 0) + 60)}"),
                _percent(group.stats.dut.loss.average),
                _percent(group.stats.wan.loss.average),
                _value_unit(group.stats.rssi.average, "dBm"),
                _value_unit(group.stats.rx_mbps.average, "Mbps"),
                _value_unit(group.stats.tx_mbps.average, "Mbps"),
            ]
        )
    lines.extend(
        _table(
            [
                "设备",
                "类型",
                "编号",
                "MAC",
                "分钟数",
                "观察时段",
                "平均DUT丢包率",
                "平均WAN丢包率",
                "平均RSSI",
                "平均接收速率",
                "平均发送速率",
            ],
            rollup_rows,
        )
    )
    lines.extend(["", "### 升级前历史观测", ""])
    legacy_rows = []
    for key in sorted(legacy_groups):
        group = legacy_groups[key]
        device_name = request.device_names.get(
            group.device_id, group.device_name or group.device_id
        )
        legacy_rows.append(
            [
                _md(device_name),
                _md(group.client_type),
                _md(group.index),
                _md(group.mac or "—"),
                str(group.sample_count),
                _md(_iso(group.first_observed)),
                _md(_iso(group.last_observed)),
                _percent(group.stats.dut.loss.average),
                _percent(group.stats.wan.loss.average),
                _value_unit(group.stats.rssi.average, "dBm"),
                _md(
                    ", ".join(f"{ip}×{count}" for ip, count in sorted(group.stats.ips.items()))
                    or "—"
                ),
            ]
        )
    lines.extend(
        _table(
            [
                "设备",
                "类型",
                "编号",
                "MAC",
                "样本数",
                "首次采样",
                "最后采样",
                "平均DUT丢包率",
                "平均WAN丢包率",
                "平均RSSI",
                "观测IP",
            ],
            legacy_rows,
        )
    )
    lines.extend(["", "### 未归属原始采样", ""])
    unassigned_rows = []
    for key in sorted(unassigned_groups):
        group = unassigned_groups[key]
        device_name = request.device_names.get(
            group.device_id, group.device_name or group.device_id
        )
        unassigned_rows.append(
            [
                _md(device_name),
                _md(group.client_type),
                _md(group.index),
                _md(group.mac or "—"),
                str(group.sample_count),
                _md(_iso(group.first_observed)),
                _md(_iso(group.last_observed)),
                _md("；".join(sorted(group.markers)) or "—"),
                _md(
                    ", ".join(f"{ip}×{count}" for ip, count in sorted(group.stats.ips.items()))
                    or "—"
                ),
            ]
        )
    lines.extend(
        _table(
            [
                "设备",
                "类型",
                "编号",
                "MAC",
                "样本数",
                "首次采样",
                "最后采样",
                "挂载标记",
                "观测IP",
            ],
            unassigned_rows,
        )
    )
    report_text = "\n".join(lines) + "\n"
    metadata = {
        "mounts": len(mount_stats),
        "raw_samples": raw_count,
        "rollup_rows": rollup_count,
        "attempts": len(attempts),
        "report_from": window_start,
        "report_to": window_end,
        "verdict": report_verdict,
        "passed_clients": passed_clients,
        "failed_clients": failed_clients,
        "inconclusive_clients": inconclusive_clients,
        "dut_verdicts": tuple(
            {
                "device_id": verdict.device_id,
                "device_name": verdict.device_name,
                "status": verdict.status,
                "passed": verdict.passed,
                "failed": verdict.failed,
                "inconclusive": verdict.inconclusive,
            }
            for verdict in dut_verdicts
        ),
    }
    return report_text, metadata


def _reserve_destination(directory: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    while True:
        candidate = directory / f"fleet-monitor-report-{stamp}-{uuid4().hex[:8]}.md"
        try:
            descriptor = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        os.close(descriptor)
        return candidate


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
    temporary_path: Path | None = None
    published = False
    try:
        destination = _reserve_destination(target_directory)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".fleet-monitor-report-", suffix=".tmp", dir=target_directory
        )
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        with store.report_snapshot() as conn:
            report_text, metadata = _build_report(conn, request, cancelled)
        if cancelled():
            raise JobCancelledError()
        with _open_text(temporary_path) as output:
            output.write(report_text)
            output.flush()
        if cancelled():
            raise JobCancelledError()
        os.replace(temporary_path, destination)
        published = True
        return ReportResult(
            path=str(destination),
            mounts=metadata["mounts"],
            raw_samples=metadata["raw_samples"],
            rollup_rows=metadata["rollup_rows"],
            attempts=metadata["attempts"],
            report_from=metadata["report_from"],
            report_to=metadata["report_to"],
            verdict=metadata["verdict"],
            passed_clients=metadata["passed_clients"],
            failed_clients=metadata["failed_clients"],
            inconclusive_clients=metadata["inconclusive_clients"],
            dut_verdicts=metadata["dut_verdicts"],
        )
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
        if not published and destination is not None and destination.exists():
            destination.unlink()
