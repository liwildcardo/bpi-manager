"""Pure client and DUT verdict rules for monitoring test reports."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

Verdict = Literal["pass", "fail", "inconclusive"]
CheckStatus = Literal["pass", "fail", "inconclusive", "not_applicable"]
ValueKind = Literal["ratio", "count"]

MIN_VALID_SAMPLES = 5
MIN_COVERAGE = 0.90
MIN_SUCCESS_RATE = 0.95
MAX_AVERAGE_LOSS = 0.05


@dataclass(frozen=True)
class VerdictReason:
    code: str
    message: str
    actual: float | int | str | None = None
    threshold: float | int | str | None = None
    client_label: str | None = None
    value_kind: ValueKind = "ratio"
    unit: str = "个"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: CheckStatus
    message: str = ""
    actual: float | int | str | None = None
    threshold: float | int | str | None = None
    value_kind: ValueKind = "ratio"
    unit: str = "个"


@dataclass(frozen=True)
class ProbeEvidence:
    success: int
    valid: int
    average_loss: float | None


@dataclass(frozen=True)
class BusinessEvidence:
    attempt_id: str
    status: str
    exit_code: int | None
    observed_at: float
    finished_at: float | None
    rx_bytes_delta: int | None
    confirmed: bool
    clipped: bool
    late_observation: bool = False
    late_confirmation: bool = False
    rx_suppressed: bool = False


@dataclass(frozen=True)
class ClientEvidence:
    mount_id: str
    label: str
    device_id: str
    client_type: str
    index: int
    mac: str
    observable_start: float
    observable_end: float
    sample_count: int
    expected_interval_s: float
    online_samples: int
    valid_state_samples: int
    disconnect_count: int
    dut: ProbeEvidence
    wan: ProbeEvidence
    wan_required: bool
    dns_success: int
    dns_valid: int
    dns_required: bool
    http_reachable: int
    http_valid: int
    http_required: bool
    business_attempts: tuple[BusinessEvidence, ...]
    disconnect_samples: int = 0


@dataclass(frozen=True)
class ClientVerdict:
    status: Verdict
    checks: tuple[CheckResult, ...]
    reasons: tuple[VerdictReason, ...]


@dataclass(frozen=True)
class DutClientResult:
    label: str
    verdict: ClientVerdict


@dataclass(frozen=True)
class DutVerdict:
    device_id: str
    device_name: str
    status: Verdict
    passed: int
    failed: int
    inconclusive: int
    reasons: tuple[VerdictReason, ...]


def _coverage(evidence: ClientEvidence) -> float:
    duration = max(0.0, evidence.observable_end - evidence.observable_start)
    expected = max(
        1,
        math.floor(duration / max(evidence.expected_interval_s, 1e-9)) + 1,
    )
    return min(1.0, evidence.sample_count / expected)


def _coverage_checks(evidence: ClientEvidence) -> list[CheckResult]:
    coverage = _coverage(evidence)
    return [
        CheckResult(
            "sample_count",
            "inconclusive" if evidence.sample_count < MIN_VALID_SAMPLES else "pass",
            f"样本数 {evidence.sample_count}",
            evidence.sample_count,
            MIN_VALID_SAMPLES,
            "count",
            "个",
        ),
        CheckResult(
            "sample_coverage",
            "inconclusive" if coverage < MIN_COVERAGE else "pass",
            f"覆盖率 {coverage:.1%}",
            coverage,
            MIN_COVERAGE,
        ),
    ]


def _association_checks(evidence: ClientEvidence) -> list[CheckResult]:
    checks: list[CheckResult] = []
    sample_status = "inconclusive" if evidence.valid_state_samples < MIN_VALID_SAMPLES else "pass"
    checks.append(
        CheckResult(
            "association_dhcp_samples",
            sample_status,
            f"有效关联/DHCP样本 {evidence.valid_state_samples}",
            evidence.valid_state_samples,
            MIN_VALID_SAMPLES,
            "count",
            "个",
        )
    )
    online_rate = evidence.online_samples / max(evidence.sample_count, 1)
    if evidence.sample_count == 0:
        checks.append(
            CheckResult(
                "association_dhcp",
                "inconclusive",
                "无有效关联/DHCP观测",
                0,
                MIN_VALID_SAMPLES,
                "count",
                "个",
            )
        )
    else:
        checks.append(
            CheckResult(
                "association_dhcp",
                "fail" if online_rate < MIN_SUCCESS_RATE else "pass",
                f"有 IPv4 在线比例 {online_rate:.1%}",
                online_rate,
                MIN_SUCCESS_RATE,
            )
        )
    checks.append(
        CheckResult(
            "disconnect_samples",
            "fail" if evidence.disconnect_samples else "pass",
            f"断开样本 {evidence.disconnect_samples}",
            evidence.disconnect_samples,
            0,
            "count",
            "个",
        )
    )
    checks.append(
        CheckResult(
            "disconnects",
            "fail" if evidence.disconnect_count else "pass",
            f"断开次数 {evidence.disconnect_count}",
            evidence.disconnect_count,
            0,
            "count",
            "次",
        )
    )
    return checks


def _probe_checks(name: str, probe: ProbeEvidence, required: bool) -> list[CheckResult]:
    if not required:
        return [CheckResult(name, "not_applicable", "不适用")]
    checks = [
        CheckResult(
            f"{name}_samples",
            "inconclusive" if probe.valid < MIN_VALID_SAMPLES else "pass",
            f"有效探测 {probe.valid}",
            probe.valid,
            MIN_VALID_SAMPLES,
            "count",
        )
    ]
    if probe.valid == 0:
        checks.append(
            CheckResult(
                name,
                "inconclusive",
                "无有效探测",
                0,
                MIN_VALID_SAMPLES,
                "count",
            )
        )
    else:
        success_rate = probe.success / probe.valid
        checks.append(
            CheckResult(
                name,
                "fail" if success_rate < MIN_SUCCESS_RATE else "pass",
                f"成功率 {success_rate:.1%}",
                success_rate,
                MIN_SUCCESS_RATE,
            )
        )
    if probe.average_loss is None:
        checks.append(
            CheckResult(
                f"{name}_loss",
                "inconclusive",
                "缺少平均丢包率" if probe.valid else "无有效探测",
                None,
                MAX_AVERAGE_LOSS,
            )
        )
    else:
        checks.append(
            CheckResult(
                f"{name}_loss",
                "fail" if probe.average_loss > MAX_AVERAGE_LOSS else "pass",
                f"平均丢包率 {probe.average_loss:.2%}",
                probe.average_loss,
                MAX_AVERAGE_LOSS,
            )
        )
    return checks


def _availability_checks(name: str, success: int, valid: int, required: bool) -> list[CheckResult]:
    if not required:
        return [CheckResult(name, "not_applicable", "不适用")]
    checks = [
        CheckResult(
            f"{name}_samples",
            "inconclusive" if valid < MIN_VALID_SAMPLES else "pass",
            f"有效探测 {valid}",
            valid,
            MIN_VALID_SAMPLES,
            "count",
        )
    ]
    if valid == 0:
        checks.append(
            CheckResult(name, "inconclusive", "无有效探测", 0, MIN_VALID_SAMPLES, "count")
        )
    else:
        success_rate = success / valid
        checks.append(
            CheckResult(
                name,
                "fail" if success_rate < MIN_SUCCESS_RATE else "pass",
                f"成功率 {success_rate:.1%}",
                success_rate,
                MIN_SUCCESS_RATE,
            )
        )
    return checks


def _business_checks(attempts: tuple[BusinessEvidence, ...]) -> list[CheckResult]:
    if not attempts:
        return [CheckResult("business_downloads", "not_applicable", "未执行")]
    explicit_failed = [
        attempt
        for attempt in attempts
        if attempt.confirmed
        and not attempt.late_observation
        and not attempt.late_confirmation
        and (
            attempt.status in ("failed", "stopped")
            or (attempt.exit_code is not None and attempt.exit_code != 0)
            or (attempt.rx_bytes_delta is not None and attempt.rx_bytes_delta <= 0)
        )
    ]
    missing_evidence = [
        attempt
        for attempt in attempts
        if attempt.status == "success"
        and not attempt.late_observation
        and not attempt.late_confirmation
        and (attempt.exit_code is None or attempt.rx_bytes_delta is None)
    ]
    late = [attempt for attempt in attempts if attempt.late_observation]
    late_confirmation = [attempt for attempt in attempts if attempt.late_confirmation]
    clipped = [
        attempt
        for attempt in attempts
        if attempt.clipped and not attempt.late_observation and not attempt.late_confirmation
    ]
    unconfirmed = [
        attempt
        for attempt in attempts
        if not attempt.confirmed
        and not attempt.late_observation
        and not attempt.late_confirmation
        and not attempt.clipped
    ]
    checks: list[CheckResult] = []
    if explicit_failed:
        attempt_ids = "、".join(attempt.attempt_id for attempt in explicit_failed)
        checks.append(
            CheckResult(
                "business_downloads",
                "fail",
                f"下载失败或实测 RX 增量不大于 0（{attempt_ids}）",
                len(explicit_failed),
                0,
                "count",
                "次",
            )
        )
    else:
        complete_successes = [
            attempt
            for attempt in attempts
            if attempt.confirmed
            and not attempt.clipped
            and not attempt.late_observation
            and not attempt.late_confirmation
            and attempt.status == "success"
            and attempt.exit_code == 0
            and attempt.rx_bytes_delta is not None
            and attempt.rx_bytes_delta > 0
        ]
        checks.append(
            CheckResult(
                "business_downloads",
                "pass",
                f"已确认成功 {len(complete_successes)} 次"
                if complete_successes
                else "没有已确认成功尝试",
            )
        )
    late_parts = []
    if any(attempt.rx_suppressed for attempt in late):
        late_parts.append("RX 未纳入")
    if any(not attempt.rx_suppressed for attempt in late):
        late_parts.append("截止时 RX 未确认")
    late_message = "截止后才观测到结果" + ("，" + "；".join(late_parts) if late_parts else "")
    for name, values, message in (
        (
            "business_missing",
            missing_evidence,
            "缺少退出码或已观测 RX 增量",
        ),
        ("business_late", late, late_message),
        ("business_late_confirmation", late_confirmation, "结果在截止后才确认"),
        ("business_clipped", clipped, "业务尝试被窗口裁切"),
        ("business_unconfirmed", unconfirmed, "下载结果未确认"),
    ):
        if values:
            attempt_ids = "、".join(attempt.attempt_id for attempt in values)
            checks.append(
                CheckResult(
                    name,
                    "inconclusive",
                    f"{message}（{attempt_ids}）",
                    len(values),
                    0,
                    "count",
                    "次",
                )
            )
    return checks


def evaluate_client(evidence: ClientEvidence) -> ClientVerdict:
    checks = [
        *_coverage_checks(evidence),
        *_association_checks(evidence),
        *_probe_checks("dut_gateway", evidence.dut, True),
        *_probe_checks("wan", evidence.wan, evidence.wan_required),
        *_availability_checks(
            "dns", evidence.dns_success, evidence.dns_valid, evidence.dns_required
        ),
        *_availability_checks(
            "http", evidence.http_reachable, evidence.http_valid, evidence.http_required
        ),
        *_business_checks(evidence.business_attempts),
    ]
    failed = [check for check in checks if check.status == "fail"]
    inconclusive = [check for check in checks if check.status == "inconclusive"]
    reason_checks = sorted(
        (check for check in checks if check.status in ("fail", "inconclusive")),
        key=lambda check: 0 if check.status == "fail" else 1,
    )
    reasons = tuple(
        VerdictReason(
            code=check.name,
            message=check.message,
            actual=check.actual,
            threshold=check.threshold,
            value_kind=check.value_kind,
            unit=check.unit,
        )
        for check in reason_checks
    )
    status: Verdict = "fail" if failed else "inconclusive" if inconclusive else "pass"
    return ClientVerdict(status, tuple(checks), reasons)


def evaluate_dut(
    device_id: str, device_name: str, clients: Sequence[DutClientResult]
) -> DutVerdict:
    passed = sum(client.verdict.status == "pass" for client in clients)
    failed = sum(client.verdict.status == "fail" for client in clients)
    inconclusive = sum(client.verdict.status == "inconclusive" for client in clients)
    reasons: list[VerdictReason] = []
    for client in clients:
        if client.verdict.status == "pass":
            continue
        if client.verdict.reasons:
            reasons.extend(
                VerdictReason(
                    code=reason.code,
                    message=reason.message,
                    actual=reason.actual,
                    threshold=reason.threshold,
                    client_label=client.label,
                    value_kind=reason.value_kind,
                    unit=reason.unit,
                )
                for reason in client.verdict.reasons
            )
        else:
            reasons.append(
                VerdictReason(
                    "client_verdict",
                    f"客户端{client.verdict.status}",
                    client_label=client.label,
                )
            )
    if not clients:
        status: Verdict = "inconclusive"
        reasons.append(
            VerdictReason(
                "no_test_clients",
                "没有纳入判定的客户端",
                0,
                1,
                value_kind="count",
            )
        )
    elif failed:
        status = "fail"
    elif inconclusive:
        status = "inconclusive"
    else:
        status = "pass"
    return DutVerdict(
        device_id,
        device_name,
        status,
        passed,
        failed,
        inconclusive,
        tuple(reasons),
    )
