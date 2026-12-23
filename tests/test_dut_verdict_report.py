from __future__ import annotations

import sqlite3

from bpi_vif_manager.webapp.monitor import MonitorStore
from bpi_vif_manager.webapp.monitor_report import ReportRequest, write_monitor_report
from bpi_vif_manager.webapp.probes import ProbeTargets
from bpi_vif_manager.webapp.report_model import ClientIdentity

MAC = "02:00:00:00:00:01"


def _request(**overrides) -> ReportRequest:
    values = {
        "device_ids": ("A",),
        "device_names": {"A": "设备A"},
        "client_type": "wireless",
        "start": 800.0,
        "end": 1200.0,
        "accepted_at": 2000.0,
        "expected_interval_s": 5.0,
        "range_mode": "custom",
        "probe_targets": ProbeTargets(),
    }
    values.update(overrides)
    return ReportRequest(**values)


def _mount(
    store: MonitorStore,
    *,
    started: float,
    ended: float | None,
    index: int = 0,
    mac: str = MAC,
    source: str = "created",
) -> str:
    mount_id = store.observe_mounts(
        "A",
        "wireless",
        [ClientIdentity(index, mac, radio="radio0", ssid="lab")],
        observed_at=started,
        source=source,
        complete=False,
    )[index]
    if ended is not None:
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


def _samples(
    store: MonitorStore,
    mount_id: str | None,
    *,
    start: float,
    index: int = 0,
    mac: str = MAC,
    count: int = 7,
    bad: bool = False,
    legacy: bool = False,
) -> None:
    store.insert(
        [
            {
                "ts": start + offset * 5.0,
                "device_id": "A",
                "device_host": "192.0.2.10",
                "device_name": "设备A",
                "client_type": "wireless",
                "index": index,
                "iface": f"phy1-sta{index}",
                "mac": mac,
                "state": "disconnect" if bad else "online",
                "ip": "" if bad else "198.51.100.2",
                "ping_dut_loss": 1.0 if bad else 0.0,
                "ping_dut_rtt": None if bad else 10.0,
                "ping_wan_loss": 1.0 if bad else 0.0,
                "ping_wan_rtt": None if bad else 20.0,
                "dns_ok": False if bad else True,
                "dns_ms": None if bad else 10.0,
                "http_code": 0 if bad else 200,
                "http_ms": None if bad else 20.0,
                "rx_bytes": 100 + offset * 10,
                "tx_bytes": 100 + offset * 5,
                "report_mount_id": mount_id,
                "report_observed_at": None if legacy else start + offset * 5.0,
            }
            for offset in range(count)
        ]
    )


def test_lifetime_verdict_uses_latest_created_mount_per_client(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        old = _mount(store, started=850.0, ended=881.0)
        _samples(store, old, start=850.0, bad=True)
        latest = _mount(store, started=1000.0, ended=1031.0)
        _samples(store, latest, start=1000.0)

        from bpi_vif_manager.webapp.monitor_report import select_verdict_mounts

        selected = select_verdict_mounts(
            [
                {
                    "mount_id": old,
                    "device_id": "A",
                    "client_type": "wireless",
                    "index": 0,
                    "started_at": 850.0,
                    "start_source": "created",
                },
                {
                    "mount_id": latest,
                    "device_id": "A",
                    "client_type": "wireless",
                    "index": 0,
                    "started_at": 1000.0,
                    "start_source": "created",
                },
            ],
            range_mode="lifetime",
            start=800.0,
            end=1200.0,
        )
        assert [mount["mount_id"] for mount in selected] == [latest]

        result = write_monitor_report(
            store,
            _request(range_mode="lifetime"),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        assert result.verdict == "pass"
        assert result.failed_clients == 0
    finally:
        store.close()


def test_custom_range_judges_every_created_mount(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        failed = _mount(store, started=850.0, ended=881.0)
        _samples(store, failed, start=850.0, bad=True)
        passed = _mount(store, started=1000.0, ended=1031.0)
        _samples(store, passed, start=1000.0)

        result = write_monitor_report(
            store,
            _request(range_mode="custom"),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        assert result.verdict == "fail"
        assert result.failed_clients == 1
        assert result.passed_clients == 1
    finally:
        store.close()


def test_discovered_and_legacy_data_never_create_pass(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        discovered = _mount(store, started=1000.0, ended=1031.0, source="discovered")
        _samples(store, discovered, start=1000.0)
        _samples(store, None, start=900.0, legacy=True)

        result = write_monitor_report(
            store,
            _request(),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        assert result.verdict == "inconclusive"
        assert result.passed_clients == 0
    finally:
        store.close()


def test_open_mount_at_cutoff_can_pass_with_evidence(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        mount_id = _mount(store, started=1000.0, ended=None)
        _samples(store, mount_id, start=1000.0, count=7)
        result = write_monitor_report(
            store,
            _request(end=1031.0),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        assert result.verdict == "pass"
        text = open(result.path, encoding="utf-8").read()
        assert "尚未确认结束" in text
    finally:
        store.close()


def test_same_mac_generations_are_separate_client_runs(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        first = _mount(store, started=850.0, ended=881.0)
        _samples(store, first, start=850.0)
        second = _mount(store, started=1000.0, ended=1031.0)
        _samples(store, second, start=1000.0)
        result = write_monitor_report(
            store,
            _request(),
            tmp_path / "reports",
            cancelled=lambda: False,
        )
        text = open(result.path, encoding="utf-8").read()
        assert result.mounts == 2
        assert result.passed_clients == 2
        assert first in text and second in text
    finally:
        store.close()
