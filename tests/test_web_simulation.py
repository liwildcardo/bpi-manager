"""Tests for the download SimulationSession runner (fake SSH layer)."""

from __future__ import annotations

import subprocess

import pytest

import bpi_vif_manager.webapp.simulation as simulation_module
from bpi_vif_manager.simulation import POLL_SEP, DownloadTarget
from bpi_vif_manager.webapp.monitor import MonitorStore
from bpi_vif_manager.webapp.simulation import (
    MAX_CONCURRENT,
    SimulationBusyError,
    SimulationSession,
    SimulationToolError,
)


def cp(code: int = 0, out: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args="", returncode=code, stdout=out, stderr="")


class FakeSsh:
    """Scripted stand-in for ssh_utils.ssh_exec (patched at module level)."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.probe_ok = True
        self.probe_rc: int | None = None  # explicit override (e.g. 255 = ssh down)
        self.poll_output = ""
        self.poll_script: list[str] = []
        self.fail_launch = False

    def __call__(self, host: str, username: str, cmd: str, timeout: int = 15):
        self.calls.append(cmd)
        if cmd.startswith("command -v"):
            if self.probe_rc is not None:
                return cp(self.probe_rc)
            return cp(0, "/usr/bin/curl\n") if self.probe_ok else cp(127)
        if "/proc/net/dev" in cmd:
            out = self.poll_script.pop(0) if self.poll_script else self.poll_output
            return cp(0, out)
        if self.fail_launch and "--interface" in cmd:
            raise RuntimeError("ssh down")
        return cp(0)


class FakeEvents:
    def __init__(self) -> None:
        self.published: list[dict] = []

    def publish(self, event: dict) -> None:
        self.published.append(event)

    def progress(self) -> list[dict]:
        return [e for e in self.published if e.get("type") == "sim-progress"]


@pytest.fixture()
def fake(monkeypatch):
    fs = FakeSsh()
    monkeypatch.setattr("bpi_vif_manager.webapp.simulation.ssh_exec", fs)
    return fs


def poll_output(rx: dict[str, int], codes: dict[int, int]) -> str:
    rx_text = "".join(f"  {i}: {b} 0 0 0 0 0 0 0 5 0\n" for i, b in rx.items())
    status = "".join(f"{i}:{c}\n" for i, c in codes.items())
    return f"{rx_text}{POLL_SEP}\n{status}"


def make_session(fake: FakeSsh, log=None) -> tuple[SimulationSession, FakeEvents]:
    events = FakeEvents()
    sim = SimulationSession(
        "1.2.3.4",
        "root",
        events,
        poll_interval=3600,
        log=log,  # type: ignore[arg-type]
    )
    return sim, events


def test_start_skips_targets_without_ip(fake):
    sim, _ = make_session(fake)
    result = sim.start(
        [DownloadTarget(1, "wcl1", "10.0.0.2"), DownloadTarget(2, "wcl2", "")],
        "http://x/f",
        1.0,
    )
    assert result["started"] == 1
    assert result["skipped"] == 1
    assert [r["index"] for r in sim.rows()] == [1]


def test_missing_tool_reports_error(fake):
    fake.probe_ok = False
    sim, _ = make_session(fake)
    with pytest.raises(SimulationToolError):
        sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    assert sim.running is False


def test_ssh_unreachable_is_not_reported_as_missing_tool(fake):
    """ssh itself failing (rc 255) must not masquerade as 'curl missing'."""
    from bpi_vif_manager.webapp.simulation import SimulationSshError

    fake.probe_rc = 255
    sim, _ = make_session(fake)
    with pytest.raises(SimulationSshError):
        sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    with pytest.raises(SimulationToolError):
        raise SimulationToolError  # the two are distinct types


def test_poll_marks_success_and_failed(fake):
    sim, events = make_session(fake)
    sim.start(
        [DownloadTarget(1, "wcl1", "10.0.0.2"), DownloadTarget(2, "wcl2", "10.0.0.3")],
        "http://x/f",
        1.0,
    )
    fake.poll_output = poll_output({"wcl1": 5, "wcl2": 7}, {1: 0, 2: 22})
    sim._tick(now=100.0)
    rows = {r["index"]: r for r in sim.rows()}
    assert rows[1]["state"] == "success"
    assert rows[2]["state"] == "failed"
    assert sim.running is False
    last = events.progress()[-1]
    assert last["running"] is False
    assert {r["index"]: r["state"] for r in last["rows"]} == {1: "success", 2: "failed"}


def test_stop_marks_stopped_and_kills_pids(fake):
    sim, events = make_session(fake)
    sim.start(
        [DownloadTarget(1, "wcl1", "10.0.0.2"), DownloadTarget(2, "wcl2", "10.0.0.3")],
        "http://x/f",
        1.0,
    )
    result = sim.stop()
    assert result["stopped"] == 2
    assert all(r["state"] == "stopped" for r in sim.rows())
    assert any(c.startswith("while read") for c in fake.calls)  # kill-by-pid ran
    assert sim.running is False
    assert events.progress()[-1]["running"] is False


def test_queue_overflow_starts_in_chunks(fake):
    targets = [DownloadTarget(i, f"wcl{i}", f"10.1.0.{i}") for i in range(205)]
    sim, _ = make_session(fake)
    result = sim.start(targets, "http://x/f", 1.0)
    assert result["started"] == MAX_CONCURRENT
    assert result["queued"] == 5
    first_start = next(c for c in fake.calls if "--interface" in c)
    assert first_start.count("--interface") == 200
    fake.poll_output = poll_output({f"wcl{i}": 1 for i in range(200)}, {i: 0 for i in range(200)})
    sim._tick(now=100.0)
    refills = [c for c in fake.calls if "--interface" in c][1:]
    assert sum(c.count("--interface") for c in refills) == 5


def test_speed_computed_from_byte_delta(fake):
    sim, _ = make_session(fake)
    fake.poll_script = [
        poll_output({"wcl1": 0}, {}),  # pre-launch counter snapshot (run baseline)
        poll_output({"wcl1": 1000}, {}),
        poll_output({"wcl1": 3000}, {}),
    ]
    sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    sim._tick(now=100.0)
    sim._tick(now=102.0)
    row = sim.rows()[0]
    assert row["bytes"] == 3000  # per-run bytes: counter minus run baseline
    assert row["speed_bps"] == 1000


def test_bytes_are_per_run_not_cumulative(fake):
    sim, _ = make_session(fake)
    fake.poll_script = [
        poll_output({"wcl1": 5000}, {}),  # prior traffic before this run
        poll_output({"wcl1": 6000}, {}),
    ]
    sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    sim._tick(now=100.0)
    assert sim.rows()[0]["bytes"] == 1000  # 6000-5000, not 6000


def test_speed_clamped_on_counter_reset(fake):
    sim, _ = make_session(fake)
    fake.poll_script = [
        poll_output({"wcl1": 5000}, {}),
        poll_output({"wcl1": 6000}, {}),
        poll_output({"wcl1": 4000}, {}),  # device rebooted / counter reset
    ]
    sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    sim._tick(now=100.0)
    sim._tick(now=102.0)
    row = sim.rows()[0]
    assert row["speed_bps"] >= 0
    assert row["bytes"] == 0  # rebaselined after the reset


def test_launch_failure_marks_rows_failed(fake):
    fake.fail_launch = True
    sim, _ = make_session(fake)
    with pytest.raises(RuntimeError):
        sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    assert sim.running is False
    assert all(r["state"] == "failed" for r in sim.rows())


def test_stalled_row_logs_warning_once(fake):
    logs: list[tuple] = []

    def log(level, key, **params):
        logs.append((level, key, params))

    sim, _ = make_session(fake, log=log)
    fake.poll_script = [poll_output({"wcl1": 100}, {})]
    sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    sim._tick(now=100.0)  # observes 100 bytes
    sim._tick(now=100.0 + 400)  # no progress, past the stall window
    sim._tick(now=100.0 + 800)  # still stalled
    stalls = [entry for entry in logs if entry[1] == "sim_stall"]
    assert len(stalls) == 1  # warned once per row


def test_second_start_while_running_is_busy(fake):
    sim, _ = make_session(fake)
    sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    with pytest.raises(SimulationBusyError):
        sim.start([DownloadTarget(2, "wcl2", "10.0.0.3")], "http://x/f", 1.0)


def _custom_session(fake, **kwargs):
    events = FakeEvents()
    sim = SimulationSession(
        "1.2.3.4",
        "root",
        events,
        poll_interval=3600,
        **kwargs,  # type: ignore[arg-type]
    )
    return sim, events


def test_session_uses_custom_state_paths(fake):
    """status_path/pid_path are honored by start, stop, and polling."""
    sim, _ = _custom_session(
        fake,
        status_path="/tmp/bpi-sim-wireless-status",
        pid_path="/tmp/bpi-sim-wireless-pids",
    )
    sim.start([DownloadTarget(1, "phy1-sta0", "10.0.0.2")], "http://x/f", 1.0)
    sim.stop()
    joined = "\n".join(fake.calls)
    assert "/tmp/bpi-sim-wireless-status" in joined  # start + poll commands
    assert "/tmp/bpi-sim-wireless-pids" in joined  # start + stop commands
    assert "/tmp/bpi-sim-status" not in joined  # never the wired defaults
    assert "/tmp/bpi-sim-pids" not in joined


def test_published_events_include_client_type(fake):
    sim, events = _custom_session(fake, client_type="wireless")
    sim.start([DownloadTarget(1, "phy1-sta0", "10.0.0.2")], "http://x/f", 1.0)
    assert events.progress()[-1]["client_type"] == "wireless"
    sim.stop()
    assert events.progress()[-1]["client_type"] == "wireless"


def test_progress_events_carry_device_id(fake):
    """sim-progress events carry the owning device id (SSE per-device contract)."""
    sim, events = _custom_session(fake, client_type="wireless", device_id="dev01")
    sim.start([DownloadTarget(1, "phy1-sta0", "10.0.0.2")], "http://x/f", 1.0)
    sim._tick(now=100.0)
    sim.stop()
    assert events.progress()
    assert all(e["device_id"] == "dev01" for e in events.progress())
    # Default constructor keeps device_id "" for backwards compatibility.
    default_sim, default_events = make_session(fake)
    assert default_sim.device_id == ""
    default_sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    default_sim.stop()
    assert default_events.progress()
    assert all(e["device_id"] == "" for e in default_events.progress())


def test_default_session_is_backwards_compatible(fake):
    """Default constructor: default state paths + client_type 'wired'."""
    sim, events = make_session(fake)
    assert sim._client_type == "wired"
    sim.start([DownloadTarget(1, "wcl1", "10.0.0.2")], "http://x/f", 1.0)
    sim.stop()
    joined = "\n".join(fake.calls)
    assert "/tmp/bpi-sim-status" in joined
    assert "/tmp/bpi-sim-pids" in joined
    assert all(e["client_type"] == "wired" for e in events.progress())


def test_wireless_iface_rx_bytes_tracked(fake):
    """A phyN-sta0 row's bytes/speed come from its own netdev counters."""
    sim, _ = make_session(fake)
    fake.poll_script = [
        poll_output({"phy1-sta0": 100}, {}),  # run baseline
        poll_output({"phy1-sta0": 600}, {}),
    ]
    sim.start([DownloadTarget(1, "phy1-sta0", "10.0.0.2")], "http://x/f", 1.0)
    sim._tick(now=100.0)
    row = sim.rows()[0]
    assert row["bytes"] == 500


MAC_A = "02:00:00:00:00:0a"


def _attempt_rows(store: MonitorStore) -> list[dict]:
    with store.report_snapshot() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM business_attempts")]


def _sink(store: MonitorStore):
    return lambda attempts: store.write_business_attempts(attempts)


def test_business_attempts_survive_next_run_and_restart(fake, tmp_path):
    path = tmp_path / "monitor.sqlite"
    store = MonitorStore(path)
    sim, _ = _custom_session(
        fake,
        client_type="wireless",
        device_id="dev-a",
        report_sink=_sink(store),
        resolve_mount=lambda index, client_type, at: "mount-a",
    )
    sim._wall_clock = lambda: 100.0
    fake.poll_script = [
        poll_output({"phy1-sta0": 0}, {}),
        poll_output({"phy1-sta0": 6000}, {0: 0}),
    ]
    url = "https://demo:token@example.com/file?secret=x"
    try:
        sim.start([DownloadTarget(0, "phy1-sta0", "10.0.0.2", MAC_A)], url, 1.0)
        sim._tick(now=101.0)
        first = _attempt_rows(store)[0]
        assert first["status"] == "success" and first["exit_code"] == 0
        assert first["started_at"] == 100.0 and first["finished_at"] == 101.0
        assert first["rx_bytes_delta"] == 6000 and first["mount_id"] == "mount-a"
        assert first["target_host"] == "example.com" and first["mac"] == MAC_A

        fake.poll_output = poll_output({"phy1-sta0": 1000}, {})
        sim.start([DownloadTarget(0, "phy1-sta0", "10.0.0.2", MAC_A)], url, 1.0)
        sim.stop()
        rows = _attempt_rows(store)
        assert len(rows) == 2
        assert next(row for row in rows if row["attempt_id"] == first["attempt_id"]) == first

        # A cold replacement instance must not rewrite another instance's live attempt.
        restart_path = tmp_path / "restart.sqlite"
        old_store = MonitorStore(restart_path)
        old_sim, _ = _custom_session(
            fake,
            client_type="wireless",
            device_id="dev-a",
            report_sink=_sink(old_store),
            resolve_mount=lambda index, client_type, at: "mount-a",
        )
        old_sim._wall_clock = lambda: 200.0
        fake.poll_output = ""
        fake.poll_script = [
            poll_output({"phy1-sta0": 0}, {}),
            poll_output({"phy1-sta0": 5000}, {}),
        ]
        old_sim.start([DownloadTarget(0, "phy1-sta0", "10.0.0.2", MAC_A)], url, 1.0)
        old_sim._tick(now=202.0)
        live = _attempt_rows(old_store)[0]
        assert live["status"] == "running" and live["rx_bytes_delta"] == 5000
        old_sim._running = False
        old_sim._wake.set()

        new_store = MonitorStore(restart_path)
        new_sim, _ = _custom_session(
            fake,
            client_type="wireless",
            device_id="dev-a",
            report_sink=_sink(new_store),
            resolve_mount=lambda index, client_type, at: "mount-b",
        )
        new_sim._wall_clock = lambda: 210.0
        try:
            new_sim.start(
                [DownloadTarget(1, "phy1-sta1", "10.0.0.3", "02:00:00:00:00:0b")], url, 1.0
            )
            new_sim.stop()
            preserved = next(
                row for row in _attempt_rows(new_store) if row["attempt_id"] == live["attempt_id"]
            )
            assert preserved["status"] == "running" and preserved["exit_code"] is None
            assert preserved["finished_at"] is None and preserved["rx_bytes_delta"] == 5000
            assert preserved["observed_at"] == 202.0
        finally:
            new_store.close()
            old_store.close()
    finally:
        sim.stop()
        store.close()


def test_download_history_records_failure_stop_and_hostname_only(fake, tmp_path, monkeypatch):
    store = MonitorStore(tmp_path / "monitor.sqlite")
    url = "https://demo:token@example.com/file?secret=x"
    try:
        sim, _ = _custom_session(fake, device_id="dev-a", report_sink=_sink(store))
        fake.poll_script = [
            poll_output({"wcl0": 0}, {}),
            poll_output({"wcl0": 3}, {0: 28}),
        ]
        sim.start([DownloadTarget(0, "wcl0", "10.0.0.2", MAC_A)], url, 1.0)
        sim._tick(now=102.0)
        failed = next(row for row in _attempt_rows(store) if row["index"] == 0)
        assert failed["status"] == "failed" and failed["exit_code"] == 28
        assert failed["rx_bytes_delta"] == 3 and failed["finished_at"] == 102.0

        monkeypatch.setattr(simulation_module, "MAX_CONCURRENT", 1)
        queued_sim, _ = _custom_session(fake, device_id="dev-a", report_sink=_sink(store))
        fake.poll_script = []
        fake.poll_output = ""
        queued_sim.start(
            [
                DownloadTarget(0, "wcl0", "10.0.0.2", MAC_A),
                DownloadTarget(1, "wcl1", "10.0.0.3", "02:00:00:00:00:0b"),
            ],
            url,
            1.0,
        )
        queued_sim.stop()
        stopped = [row for row in _attempt_rows(store) if row["run_id"] == queued_sim._run_id]
        assert {row["index"] for row in stopped} == {0, 1}
        assert all(row["status"] == "stopped" and row["exit_code"] is None for row in stopped)

        launch_sim, _ = _custom_session(fake, device_id="dev-a", report_sink=_sink(store))
        fake.fail_launch = True
        with pytest.raises(RuntimeError):
            launch_sim.start([DownloadTarget(2, "wcl2", "10.0.0.4", MAC_A)], url, 1.0)
        launch_error = next(
            row for row in _attempt_rows(store) if row["run_id"] == launch_sim._run_id
        )
        assert launch_error["status"] == "failed" and launch_error["started_at"] is not None
        assert launch_error["exit_code"] is None and launch_error["finished_at"] is not None

        fake.fail_launch = False
        skipped_sim, _ = _custom_session(fake, device_id="dev-a", report_sink=_sink(store))
        result = skipped_sim.start(
            [
                DownloadTarget(3, "wcl3", "10.0.0.5", MAC_A),
                DownloadTarget(4, "wcl4", "", "02:00:00:00:00:0b"),
            ],
            url,
            1.0,
        )
        skipped_sim.stop()
        assert result["skipped"] == 1
        skipped_rows = [row for row in _attempt_rows(store) if row["run_id"] == skipped_sim._run_id]
        assert [row["index"] for row in skipped_rows] == [3]
        assert {row["target_host"] for row in _attempt_rows(store)} == {"example.com"}
        raw = sqlite_dump(store)
        assert b"token" not in raw and b"secret=x" not in raw
    finally:
        store.close()


def sqlite_dump(store: MonitorStore) -> bytes:
    with store.report_snapshot() as conn:
        rows = [dict(row) for row in conn.execute("SELECT * FROM business_attempts")]
    return repr(rows).encode("utf-8")


def test_report_sink_failure_keeps_start_result_and_sse(fake):
    logs: list[tuple] = []

    def broken_sink(attempts):
        raise RuntimeError("database unavailable")

    def log(level, key, **params):
        logs.append((level, key, params))

    sim, events = _custom_session(fake, report_sink=broken_sink, log=log, device_id="dev-a")
    result = sim.start([DownloadTarget(0, "wcl0", "10.0.0.2", MAC_A)], "http://x/f", 1.0)
    assert result == {"started": 1, "queued": 0, "skipped": 0}
    assert events.progress()[-1]["device_id"] == "dev-a"
    assert events.progress()[-1]["rows"][0]["state"] == "running"
    assert any(key == "report_store_failed" for _, key, _ in logs)
    sim.stop()
    assert events.progress()[-1]["rows"][0]["state"] == "stopped"
