"""Pure client and DUT verdict rules for monitoring test reports."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

Verdict = Literal["pass", "fail", "inconclusive"]
CheckStatus = Literal["pass", "fail", "inconclusive", "not_applicable"]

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


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: CheckStatus
    message: str = ""
    actual: float | int | str | None = None
    threshold: float | int | str | None = None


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


def _coverage_check(evidence: ClientEvidence) -> CheckResult:
    coverage = _coverage(evidence)
    if evidence.sample_count < MIN_VALID_SAMPLES or coverage < MIN_COVERAGE:
        return CheckResult(
            "sample_coverage",
            "inconclusive",
            f"样本数 {evidence.sample_count}，覆盖率 {coverage:.1%}",
            coverage,
            MIN_COVERAGE,
        )
    return CheckResult(
        "sample_coverage",
        "pass",
        f"样本数 {evidence.sample_count}，覆盖率 {coverage:.1%}",
        coverage,
        MIN_COVERAGE,
    )


def _association_checks(evidence: ClientEvidence) -> list[CheckResult]:
    checks: list[CheckResult] = []
    if evidence.valid_state_samples < MIN_VALID_SAMPLES:
        checks.append(
            CheckResult(
                "association_dhcp",
                "inconclusive",
                f"有效关联/DHCP样本 {evidence.valid_state_samples}",
                evidence.valid_state_samples,
                MIN_VALID_SAMPLES,
            )
        )
    else:
        online_rate = evidence.online_samples / max(evidence.sample_count, 1)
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
            "disconnects",
            "fail" if evidence.disconnect_count else "pass",
            f"断开次数 {evidence.disconnect_count}",
            evidence.disconnect_count,
            0,
        )
    )
    return checks


def _probe_check(name: str, probe: ProbeEvidence, required: bool) -> CheckResult:
    if not required:
        return CheckResult(name, "not_applicable", "不适用")
    if probe.valid < MIN_VALID_SAMPLES:
        return CheckResult(
            name,
            "inconclusive",
            f"有效探测 {probe.valid}",
            probe.valid,
            MIN_VALID_SAMPLES,
        )
    success_rate = probe.success / probe.valid
    if probe.average_loss is None:
        return CheckResult(
            name,
            "inconclusive",
            "缺少平均丢包率",
            None,
            MAX_AVERAGE_LOSS,
        )
    failed = success_rate < MIN_SUCCESS_RATE or probe.average_loss > MAX_AVERAGE_LOSS
    return CheckResult(
        name,
        "fail" if failed else "pass",
        f"成功率 {success_rate:.1%}，平均丢包率 {probe.average_loss:.2%}",
        success_rate,
        MIN_SUCCESS_RATE,
    )


def _availability_check(name: str, success: int, valid: int, required: bool) -> CheckResult:
    if not required:
        return CheckResult(name, "not_applicable", "不适用")
    if valid < MIN_VALID_SAMPLES:
        return CheckResult(name, "inconclusive", f"有效探测 {valid}", valid, MIN_VALID_SAMPLES)
    success_rate = success / valid
    return CheckResult(
        name,
        "fail" if success_rate < MIN_SUCCESS_RATE else "pass",
        f"成功率 {success_rate:.1%}",
        success_rate,
        MIN_SUCCESS_RATE,
    )


def _business_check(attempts: tuple[BusinessEvidence, ...]) -> CheckResult:
    if not attempts:
        return CheckResult("business_downloads", "not_applicable", "未执行")
    unconfirmed = [attempt for attempt in attempts if not attempt.confirmed or attempt.clipped]
    if unconfirmed:
        attempt_ids = "、".join(attempt.attempt_id for attempt in unconfirmed)
        return CheckResult(
            "business_downloads",
            "inconclusive",
            f"未确认或窗口裁切的下载尝试 {len(unconfirmed)} 次（{attempt_ids}）",
            len(unconfirmed),
            0,
        )
    failed = [
        attempt
        for attempt in attempts
        if attempt.status != "success"
        or attempt.exit_code != 0
        or attempt.rx_bytes_delta is None
        or attempt.rx_bytes_delta <= 0
    ]
    if failed:
        attempt_ids = "、".join(attempt.attempt_id for attempt in failed)
        return CheckResult(
            "business_downloads",
            "fail",
            f"下载失败或无有效 RX 增量 {len(failed)} 次（{attempt_ids}）",
            len(failed),
            0,
        )
    return CheckResult("business_downloads", "pass", f"成功 {len(attempts)} 次")


def evaluate_client(evidence: ClientEvidence) -> ClientVerdict:
    checks = [
        _coverage_check(evidence),
        *_association_checks(evidence),
        _probe_check("dut_gateway", evidence.dut, True),
        _probe_check("wan", evidence.wan, evidence.wan_required),
        _availability_check("dns", evidence.dns_success, evidence.dns_valid, evidence.dns_required),
        _availability_check(
            "http", evidence.http_reachable, evidence.http_valid, evidence.http_required
        ),
        _business_check(evidence.business_attempts),
    ]
    failed = [check for check in checks if check.status == "fail"]
    inconclusive = [check for check in checks if check.status == "inconclusive"]
    reasons = tuple(
        VerdictReason(
            code=check.name,
            message=check.message,
            actual=check.actual,
            threshold=check.threshold,
        )
        for check in checks
        if check.status in ("fail", "inconclusive")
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
        reasons.append(VerdictReason("no_test_clients", "没有纳入判定的客户端", 0, 1))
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
