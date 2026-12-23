from __future__ import annotations

from dataclasses import replace

from bpi_vif_manager.webapp.report_verdict import (
    BusinessEvidence,
    ClientEvidence,
    ProbeEvidence,
    evaluate_client,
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
        online_samples=20,
        valid_state_samples=20,
        disconnect_count=0,
        dut=ProbeEvidence(20, 20, 0.0),
        wan=ProbeEvidence(20, 20, 0.0),
        wan_required=True,
        dns_success=20,
        dns_valid=20,
        dns_required=True,
        http_reachable=20,
        http_valid=20,
        http_required=True,
        business_attempts=(),
    )
    return replace(evidence, **overrides)


def _business(**overrides) -> BusinessEvidence:
    value = BusinessEvidence(
        attempt_id="attempt-1",
        status="success",
        exit_code=0,
        observed_at=80.0,
        finished_at=80.0,
        rx_bytes_delta=123,
        confirmed=True,
        clipped=False,
        late_observation=False,
        late_confirmation=False,
    )
    return replace(value, **overrides)


def test_low_sample_counts_preserve_measured_failures():
    verdict = evaluate_client(
        _evidence(
            sample_count=4,
            online_samples=0,
            valid_state_samples=4,
            dut=ProbeEvidence(0, 4, 1.0),
            wan=ProbeEvidence(0, 4, 1.0),
            dns_success=0,
            dns_valid=4,
            http_reachable=0,
            http_valid=4,
        )
    )
    assert verdict.status == "fail"
    assert {"association_dhcp", "dut_gateway", "wan", "dns", "http"} <= {
        reason.code for reason in verdict.reasons
    }


def test_failed_download_and_running_download_reports_fail_and_unconfirmed():
    failed = _business(attempt_id="failed-attempt", status="failed", exit_code=1, rx_bytes_delta=0)
    running = _business(
        attempt_id="running-attempt",
        status="running",
        exit_code=None,
        rx_bytes_delta=None,
        confirmed=False,
    )
    verdict = evaluate_client(_evidence(business_attempts=(failed, running)))
    assert verdict.status == "fail"
    assert {"business_downloads", "business_unconfirmed"} <= {
        reason.code for reason in verdict.reasons
    }


def test_missing_download_evidence_is_inconclusive_not_failed():
    missing_rx = _business(rx_bytes_delta=None)
    missing_exit = _business(exit_code=None)
    assert evaluate_client(_evidence(business_attempts=(missing_rx,))).status == "inconclusive"
    assert evaluate_client(_evidence(business_attempts=(missing_exit,))).status == "inconclusive"
    assert (
        evaluate_client(_evidence(business_attempts=(_business(rx_bytes_delta=0),))).status
        == "fail"
    )
    assert (
        evaluate_client(
            _evidence(
                business_attempts=(_business(status="failed", exit_code=None, rx_bytes_delta=None),)
            )
        ).status
        == "fail"
    )


def test_late_download_observation_is_inconclusive():
    late = _business(confirmed=False, clipped=True, late_observation=True)
    verdict = evaluate_client(_evidence(business_attempts=(late,)))
    assert verdict.status == "inconclusive"
    assert "business_late" in {reason.code for reason in verdict.reasons}


def test_loss_only_failure_reports_loss_actual_and_threshold():
    verdict = evaluate_client(_evidence(dut=ProbeEvidence(20, 20, 0.10)))
    loss_check = next(check for check in verdict.checks if check.name == "dut_gateway_loss")
    assert loss_check.status == "fail"
    assert loss_check.actual == 0.10 and loss_check.threshold == 0.05
    assert evaluate_client(_evidence(dut=ProbeEvidence(20, 20, 0.05))).status == "pass"


def test_insufficient_count_reasons_are_typed_as_counts():
    verdict = evaluate_client(
        _evidence(
            sample_count=1,
            online_samples=1,
            valid_state_samples=1,
            dut=ProbeEvidence(1, 1, 0.0),
            wan=ProbeEvidence(1, 1, 0.0),
            dns_success=1,
            dns_valid=1,
            http_reachable=1,
            http_valid=1,
        )
    )
    count_reasons = {
        reason.code: reason for reason in verdict.reasons if reason.code.endswith("_samples")
    }
    assert {"association_dhcp_samples", "dut_gateway_samples"} <= set(count_reasons)
    assert all(reason.value_kind == "count" for reason in count_reasons.values())
    assert all(reason.threshold == 5 for reason in count_reasons.values())


def test_zero_valid_state_observations_are_inconclusive_not_failed():
    empty = evaluate_client(
        _evidence(
            sample_count=0,
            online_samples=0,
            valid_state_samples=0,
            dut=ProbeEvidence(0, 0, None),
            wan=ProbeEvidence(0, 0, None),
            dns_success=0,
            dns_valid=0,
            http_reachable=0,
            http_valid=0,
        )
    )
    all_unknown = evaluate_client(
        _evidence(
            sample_count=4,
            online_samples=0,
            valid_state_samples=0,
            dut=ProbeEvidence(4, 4, 0.0),
            wan=ProbeEvidence(4, 4, 0.0),
            dns_success=4,
            dns_valid=4,
            http_reachable=4,
            http_valid=4,
        )
    )
    assert empty.status == "inconclusive"
    assert all_unknown.status == "fail"


def test_late_failed_download_and_late_confirmation_are_inconclusive():
    late_failed = _business(
        status="failed",
        exit_code=1,
        rx_bytes_delta=0,
        confirmed=False,
        clipped=True,
        late_observation=True,
    )
    late_confirmation = _business(
        confirmed=False,
        clipped=True,
        late_confirmation=True,
    )
    assert evaluate_client(_evidence(business_attempts=(late_failed,))).status == "inconclusive"
    verdict = evaluate_client(_evidence(business_attempts=(late_confirmation,)))
    assert verdict.status == "inconclusive"
    assert "business_late_confirmation" in {reason.code for reason in verdict.reasons}


def test_dut_reason_preserves_count_type_and_unit():
    from bpi_vif_manager.webapp.report_verdict import DutClientResult, evaluate_dut

    client = evaluate_client(
        _evidence(
            sample_count=1,
            online_samples=1,
            valid_state_samples=1,
            dut=ProbeEvidence(1, 1, 0.0),
            wan=ProbeEvidence(1, 1, 0.0),
            dns_success=1,
            dns_valid=1,
            http_reachable=1,
            http_valid=1,
        )
    )
    dut = evaluate_dut("dut-1", "DUT-1", [DutClientResult("client-1", client)])
    reason = next(item for item in dut.reasons if item.code == "dut_gateway_samples")
    assert reason.value_kind == "count" and reason.unit == "个"


def test_business_summary_counts_only_complete_successes():
    success = _business(attempt_id="success-attempt")
    running = _business(
        attempt_id="running-attempt",
        status="running",
        exit_code=None,
        rx_bytes_delta=None,
        confirmed=False,
    )
    verdict = evaluate_client(_evidence(business_attempts=(success, running)))
    business_check = next(check for check in verdict.checks if check.name == "business_downloads")
    assert business_check.message == "已确认成功 1 次"

    late_failed = _business(
        attempt_id="late-failed",
        status="failed",
        exit_code=1,
        rx_bytes_delta=0,
        confirmed=False,
        clipped=True,
        late_observation=True,
    )
    verdict = evaluate_client(_evidence(business_attempts=(late_failed,)))
    business_check = next(check for check in verdict.checks if check.name == "business_downloads")
    assert business_check.message == "没有已确认成功尝试"


def test_running_download_with_zero_rx_is_inconclusive_not_failed():
    running = _business(
        status="running",
        exit_code=None,
        rx_bytes_delta=0,
        confirmed=False,
    )
    verdict = evaluate_client(_evidence(business_attempts=(running,)))
    assert verdict.status == "inconclusive"
    assert "business_downloads" not in {reason.code for reason in verdict.reasons}


def test_failure_reasons_are_ordered_before_inconclusive_reasons():
    verdict = evaluate_client(
        _evidence(
            sample_count=4,
            online_samples=4,
            valid_state_samples=4,
            wan=ProbeEvidence(0, 4, 1.0),
        )
    )
    statuses = [
        next(check.status for check in verdict.checks if check.name == reason.code)
        for reason in verdict.reasons
    ]
    assert statuses[0] == "fail"
    assert "inconclusive" in statuses and statuses.index("fail") < statuses.index("inconclusive")


def test_sample_count_has_explicit_count_threshold():
    verdict = evaluate_client(
        _evidence(
            sample_count=4,
            online_samples=4,
            valid_state_samples=4,
            dut=ProbeEvidence(4, 4, 0.0),
            wan=ProbeEvidence(4, 4, 0.0),
            dns_success=4,
            dns_valid=4,
            http_reachable=4,
            http_valid=4,
        )
    )
    reason = next(item for item in verdict.reasons if item.code == "sample_count")
    assert reason.actual == 4 and reason.threshold == 5
    assert reason.value_kind == "count" and reason.unit == "个"


def test_disconnect_samples_and_transitions_have_separate_units():
    verdict = evaluate_client(_evidence(disconnect_samples=3, disconnect_count=1))
    reasons = {reason.code: reason for reason in verdict.reasons}
    assert reasons["disconnect_samples"].actual == 3
    assert reasons["disconnect_samples"].unit == "个"
    assert reasons["disconnects"].actual == 1
    assert reasons["disconnects"].unit == "次"

    clipped_success = _business(attempt_id="clipped-success", clipped=True)
    verdict = evaluate_client(_evidence(business_attempts=(clipped_success,)))
    business_check = next(check for check in verdict.checks if check.name == "business_downloads")
    assert business_check.message == "没有已确认成功尝试"
