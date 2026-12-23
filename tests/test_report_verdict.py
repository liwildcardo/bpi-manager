from __future__ import annotations

from dataclasses import replace

from bpi_vif_manager.webapp.report_verdict import (
    BusinessEvidence,
    ClientEvidence,
    DutClientResult,
    ProbeEvidence,
    evaluate_client,
    evaluate_dut,
)


def _evidence(**overrides) -> ClientEvidence:
    evidence = ClientEvidence(
        mount_id="mount-1",
        label="wireless #0",
        device_id="dut-1",
        client_type="wireless",
        index=0,
        mac="02:00:00:00:00:01",
        observable_start=0.0,
        observable_end=90.0,
        sample_count=20,
        expected_interval_s=10.0,
        online_samples=19,
        valid_state_samples=20,
        disconnect_count=0,
        dut=ProbeEvidence(19, 20, 0.05),
        wan=ProbeEvidence(19, 20, 0.05),
        wan_required=True,
        dns_success=19,
        dns_valid=20,
        dns_required=True,
        http_reachable=19,
        http_valid=20,
        http_required=True,
        business_attempts=(),
    )
    return replace(evidence, **overrides)


def test_client_passes_at_exact_threshold_boundaries():
    assert evaluate_client(_evidence()).status == "pass"

    # 18 / 20 = 0.9，且关联/DHCP 与探测仍全部合格。
    coverage_boundary = _evidence(
        observable_end=190.0,
        sample_count=18,
        online_samples=18,
        valid_state_samples=18,
    )
    assert evaluate_client(coverage_boundary).status == "pass"


def test_client_fails_on_disconnect_and_lost_probes():
    assert evaluate_client(_evidence(disconnect_count=1)).status == "fail"
    assert evaluate_client(_evidence(dut=ProbeEvidence(18, 20, 0.05))).status == "fail"
    assert evaluate_client(_evidence(dut=ProbeEvidence(19, 20, 0.051))).status == "fail"


def test_client_inconclusive_when_evidence_is_insufficient():
    too_few_samples = _evidence(sample_count=4, online_samples=4, valid_state_samples=4)
    assert evaluate_client(too_few_samples).status == "inconclusive"

    low_coverage = _evidence(
        observable_end=190.0,
        sample_count=17,
        online_samples=17,
        valid_state_samples=17,
    )
    assert evaluate_client(low_coverage).status == "inconclusive"


def test_client_business_attempts_are_required_only_when_present():
    no_business = evaluate_client(_evidence())
    assert no_business.status == "pass"
    assert (
        next(check for check in no_business.checks if check.name == "business_downloads").status
        == "not_applicable"
    )

    def attempt(**overrides):
        value = BusinessEvidence(
            attempt_id="attempt-1",
            status="success",
            exit_code=0,
            observed_at=100.0,
            finished_at=100.0,
            rx_bytes_delta=1,
            confirmed=True,
            clipped=False,
        )
        return replace(value, **overrides)

    assert evaluate_client(_evidence(business_attempts=(attempt(),))).status == "pass"
    assert (
        evaluate_client(_evidence(business_attempts=(attempt(status="failed"),))).status == "fail"
    )
    assert (
        evaluate_client(_evidence(business_attempts=(attempt(rx_bytes_delta=0),))).status == "fail"
    )
    assert (
        evaluate_client(_evidence(business_attempts=(attempt(confirmed=False),))).status
        == "inconclusive"
    )
    assert (
        evaluate_client(_evidence(business_attempts=(attempt(clipped=True),))).status
        == "inconclusive"
    )


def test_blank_dut_target_is_required_and_unresolved_gateway_is_inconclusive():
    verdict = evaluate_client(_evidence(dut=ProbeEvidence(0, 0, None)))
    assert verdict.status == "inconclusive"
    assert "dut_gateway" in {check.name for check in verdict.checks}


def test_dut_requires_all_clients_and_preserves_failure_reasons():
    passed = evaluate_client(_evidence())
    failed = evaluate_client(_evidence(disconnect_count=1))
    inconclusive = evaluate_client(
        _evidence(sample_count=4, online_samples=4, valid_state_samples=4)
    )

    all_passed = evaluate_dut("dut-1", "DUT-1", [DutClientResult("client-a", passed)])
    assert all_passed.status == "pass" and all_passed.passed == 1

    any_failed = evaluate_dut(
        "dut-1",
        "DUT-1",
        [DutClientResult("client-a", passed), DutClientResult("client-b", failed)],
    )
    assert any_failed.status == "fail" and any_failed.failed == 1
    assert any_failed.reasons

    any_inconclusive = evaluate_dut(
        "dut-1",
        "DUT-1",
        [DutClientResult("client-a", passed), DutClientResult("client-b", inconclusive)],
    )
    assert any_inconclusive.status == "inconclusive" and any_inconclusive.inconclusive == 1

    assert evaluate_dut("dut-1", "DUT-1", []).status == "inconclusive"
