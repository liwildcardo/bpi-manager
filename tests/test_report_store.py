"""Persistent client-mount and business-attempt contracts."""

from __future__ import annotations

import sqlite3
import threading

import pytest

from bpi_vif_manager.webapp.exporter import sample_csv
from bpi_vif_manager.webapp.monitor import SAMPLE_COLUMNS, MonitorStore
from bpi_vif_manager.webapp.report_model import BusinessAttempt, ClientIdentity

DAY_S = 86400.0
MAC_A = "02:00:00:00:00:0a"
MAC_B = "02:00:00:00:00:0b"


def _legacy_db(path) -> None:
    """Create a database using only the pre-report sample/event schema."""
    definitions = (
        ("ts", "REAL NOT NULL"),
        ("device_id", "TEXT NOT NULL"),
        ("device_host", "TEXT NOT NULL DEFAULT ''"),
        ("device_name", "TEXT NOT NULL DEFAULT ''"),
        ("client_type", "TEXT NOT NULL"),
        ("index", "INTEGER NOT NULL"),
        ("iface", "TEXT NOT NULL DEFAULT ''"),
        ("mac", "TEXT NOT NULL DEFAULT ''"),
        ("state", "TEXT NOT NULL DEFAULT ''"),
        ("tx_rate", "REAL"),
        ("rx_rate", "REAL"),
        ("rssi", "REAL"),
        ("ip", "TEXT NOT NULL DEFAULT ''"),
        ("ping_dut_rtt", "REAL"),
        ("ping_dut_loss", "REAL"),
        ("ping_wan_rtt", "REAL"),
        ("ping_wan_loss", "REAL"),
        ("dns_ok", "INTEGER"),
        ("dns_ms", "REAL"),
        ("http_code", "INTEGER"),
        ("http_ms", "REAL"),
        ("rx_bps", "REAL"),
        ("tx_bps", "REAL"),
        ("rx_bytes", "INTEGER"),
        ("tx_bytes", "INTEGER"),
    )
    assert tuple(name for name, _ in definitions) == SAMPLE_COLUMNS
    columns = ", ".join(f'"{name}" {kind}' for name, kind in definitions)
    quoted = ", ".join(f'"{name}"' for name, _ in definitions)
    values = {
        "ts": 1_999_999_900.0,
        "device_id": "legacy-device",
        "device_host": "192.0.2.10",
        "device_name": "升级前设备",
        "client_type": "wireless",
        "index": 0,
        "iface": "phy1-sta0",
        "mac": MAC_A,
        "state": "online",
        "ip": "198.51.100.2",
        "rx_bps": 0.0,
        "tx_bps": 12.5,
        "ping_wan_loss": 1.0,
    }
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            f"""
            CREATE TABLE samples ({columns});
            CREATE TABLE samples_1m ({columns},
                PRIMARY KEY ("ts", "device_id", "client_type", "index"));
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE events (
                ts REAL NOT NULL,
                device_id TEXT NOT NULL DEFAULT '',
                level TEXT NOT NULL DEFAULT '',
                text TEXT NOT NULL DEFAULT ''
            );
            """
        )
        conn.execute(
            f"INSERT INTO samples ({quoted}) VALUES ({', '.join('?' for _ in definitions)})",
            tuple(values.get(name) for name, _ in definitions),
        )
        conn.commit()
    finally:
        conn.close()


def _marked_sample(ts: float = 1_999_999_950.0) -> dict:
    return {
        "ts": ts,
        "device_id": "legacy-device",
        "device_host": "192.0.2.10",
        "device_name": "升级前设备",
        "client_type": "wireless",
        "index": 0,
        "iface": "phy1-sta0",
        "mac": MAC_A,
        "state": "online",
        "ip": "198.51.100.3",
        "report_mount_id": "marked-mount",
        "report_observed_at": ts - 0.25,
    }


def test_mount_identity_reuse_and_partial_snapshot(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        identity = ClientIdentity(0, "02-00-00-00-00-0A", radio="radio0", ssid="lab")
        first = store.observe_mounts(
            "A", "wireless", [identity], observed_at=100.0, source="created", complete=False
        )
        first_id = first[0]
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 100.0) == first_id
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 119.5) == first_id

        wired = store.observe_mounts(
            "A", "wired", [identity], observed_at=105.0, source="created", complete=False
        )
        other_device = store.observe_mounts(
            "B", "wireless", [identity], observed_at=106.0, source="created", complete=False
        )
        assert wired[0] != first_id
        assert other_device[0] != first_id

        closed = store.observe_mounts(
            "A", "wireless", [], observed_at=120.0, source="deleted", complete=True
        )
        assert closed == {}
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 120.0) is None
        assert store.find_mount_id("A", "wired", 0, MAC_A, 120.0) == wired[0]
        assert store.find_mount_id("B", "wireless", 0, MAC_A, 120.0) == other_device[0]

        recreated = store.observe_mounts(
            "A", "wireless", [identity], observed_at=130.0, source="created", complete=False
        )
        assert recreated[0] != first_id
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 129.5) is None
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 130.0) == recreated[0]

        repeated = store.observe_mounts(
            "A", "wireless", [identity], observed_at=130.0, source="created", complete=False
        )
        assert repeated == recreated
        partial_empty = store.observe_mounts(
            "A", "wireless", [], observed_at=140.0, source="discovered", complete=False
        )
        assert partial_empty == {}
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 140.0) == recreated[0]
    finally:
        store.close()


def test_report_schema_upgrades_existing_db_and_retains_open_mount(tmp_path):
    path = tmp_path / "monitor.sqlite"
    _legacy_db(path)
    store = MonitorStore(path)
    try:
        legacy = store.query(["legacy-device"], 0.0, 2_000_000_000.0)
        assert len(legacy) == 1
        assert legacy[0]["device_name"] == "升级前设备"
        assert legacy[0]["rx_bps"] == 0.0
        assert set(legacy[0]) == set(SAMPLE_COLUMNS)
        assert list(sample_csv(legacy).splitlines()[0].split(",")) == list(SAMPLE_COLUMNS)

        conn = sqlite3.connect(path)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(samples)")}
            assert {"report_mount_id", "report_observed_at"} <= columns
            assert conn.execute(
                "SELECT report_mount_id, report_observed_at FROM samples WHERE ts = ?",
                (1_999_999_900.0,),
            ).fetchone() == (None, None)
        finally:
            conn.close()

        store.insert([_marked_sample()])
        queried = store.query(["legacy-device"], 1_999_999_940.0, 2_000_000_000.0)
        assert len(queried) == 1
        assert set(queried[0]) == set(SAMPLE_COLUMNS)
        csv_text = sample_csv(queried)
        assert "marked-mount" not in csv_text
        assert "report_observed_at" not in csv_text
        conn = sqlite3.connect(path)
        try:
            assert conn.execute(
                "SELECT report_mount_id, report_observed_at FROM samples WHERE ts = ?",
                (1_999_999_950.0,),
            ).fetchone() == ("marked-mount", 1_999_999_949.75)
        finally:
            conn.close()

        store.close()
        store = MonitorStore(path)
        assert store.query(["legacy-device"], 1_999_999_940.0, 2_000_000_000.0)[0]["ip"] == (
            "198.51.100.3"
        )

        now = 2_000_000_000.0
        old = now - 31 * DAY_S
        open_mount = store.observe_mounts(
            "open-device",
            "wireless",
            [ClientIdentity(0, MAC_A)],
            observed_at=old - 100.0,
            source="created",
            complete=False,
        )[0]
        closed_mount = store.observe_mounts(
            "closed-device",
            "wireless",
            [ClientIdentity(0, MAC_B)],
            observed_at=old - 200.0,
            source="created",
            complete=False,
        )[0]
        store.observe_mounts(
            "closed-device",
            "wireless",
            [],
            observed_at=old,
            source="deleted",
            complete=True,
        )
        store.write_business_attempts(
            [
                BusinessAttempt(
                    attempt_id="old-done",
                    run_id="old-run",
                    device_id="closed-device",
                    client_type="wireless",
                    index=0,
                    mac=MAC_B,
                    mount_id=closed_mount,
                    target_host="https://demo:token@example.com/file?secret=x",
                    queued_at=old - 5.0,
                    started_at=old - 4.0,
                    finished_at=old,
                    observed_at=old,
                    status="success",
                    exit_code=0,
                    rx_bytes_delta=0,
                ),
                BusinessAttempt(
                    attempt_id="old-running",
                    run_id="old-running-run",
                    device_id="open-device",
                    client_type="wireless",
                    index=0,
                    mac=MAC_A,
                    mount_id=open_mount,
                    queued_at=old - 2.0,
                    started_at=old - 1.0,
                    observed_at=old,
                    status="running",
                    rx_bytes_delta=17,
                ),
                BusinessAttempt(
                    attempt_id="recent-queued",
                    run_id="recent-run",
                    device_id="open-device",
                    client_type="wireless",
                    index=0,
                    mac=MAC_A,
                    mount_id=open_mount,
                    queued_at=now - 2.0,
                    observed_at=now - 1.0,
                    status="queued",
                ),
            ]
        )

        store.prune(now)
        conn = sqlite3.connect(path)
        try:
            mounts = {row[0] for row in conn.execute("SELECT mount_id FROM client_mounts")}
            attempts = {row[0] for row in conn.execute("SELECT attempt_id FROM business_attempts")}
        finally:
            conn.close()
        assert mounts == {open_mount}
        assert attempts == {"recent-queued"}
    finally:
        store.close()


def test_report_snapshot_has_consistent_rows_while_writes_continue(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        store.insert([_marked_sample(10.0)])
        with store.report_snapshot() as conn:
            assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 1

            writer = threading.Thread(target=store.insert, args=([_marked_sample(20.0)],))
            writer.start()
            writer.join(timeout=3.0)
            assert not writer.is_alive()

            assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 1
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("DELETE FROM samples")

        with store.report_snapshot() as conn:
            rows = conn.execute(
                "SELECT report_mount_id, report_observed_at FROM samples ORDER BY ts"
            ).fetchall()
        assert [tuple(row) for row in rows] == [
            ("marked-mount", 9.75),
            ("marked-mount", 19.75),
        ]
    finally:
        store.close()


def test_old_complete_snapshot_cannot_override_new_observation(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        identity = ClientIdentity(0, MAC_A)
        original = store.observe_mounts(
            "A", "wireless", [identity], observed_at=200.0, source="discovered", complete=True
        )[0]
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 205.0) == original

        newer_partial = store.observe_mounts(
            "A", "wireless", [identity], observed_at=210.0, source="discovered", complete=False
        )
        assert newer_partial == {0: original}
        stale_complete = store.observe_mounts(
            "A", "wireless", [], observed_at=205.0, source="absence_seen", complete=True
        )
        assert stale_complete == {}
        assert store.find_mount_id("A", "wireless", 0, MAC_A, 220.0) == original
    finally:
        store.close()


def test_business_attempt_upsert_keeps_terminal_and_normalizes_host(tmp_path):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        running = BusinessAttempt(
            attempt_id="attempt-1",
            run_id="run-1",
            device_id="A",
            client_type="wireless",
            index=0,
            mac="02-00-00-00-00-0A",
            mount_id="mount-1",
            target_host="https://demo:token@Example.COM/file?secret=x",
            rate_mbps=12.5,
            queued_at=100.0,
            started_at=101.0,
            observed_at=102.0,
            status="running",
            rx_bytes_delta=0,
        )
        store.write_business_attempts([running])
        finished = BusinessAttempt(
            attempt_id="attempt-1",
            run_id="run-1",
            device_id="A",
            client_type="wireless",
            index=0,
            mac=MAC_A,
            mount_id="mount-1",
            target_host="example.com",
            rate_mbps=12.5,
            queued_at=100.0,
            started_at=101.0,
            finished_at=103.0,
            observed_at=103.0,
            status="success",
            exit_code=0,
            rx_bytes_delta=0,
        )
        store.write_business_attempts([finished])
        rollback = BusinessAttempt(
            attempt_id="attempt-1",
            run_id="run-1",
            device_id="A",
            client_type="wireless",
            index=0,
            mac=MAC_A,
            mount_id="mount-1",
            target_host="example.com",
            rate_mbps=12.5,
            queued_at=100.0,
            observed_at=104.0,
            status="running",
        )
        store.write_business_attempts([rollback])

        with store.report_snapshot() as conn:
            row = conn.execute(
                "SELECT target_host, status, exit_code, finished_at, observed_at "
                "FROM business_attempts WHERE attempt_id = 'attempt-1'"
            ).fetchone()
        assert tuple(row) == ("example.com", "success", 0, 103.0, 103.0)
    finally:
        store.close()
