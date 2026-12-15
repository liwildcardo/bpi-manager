"""Task 3 tests: simulation REST routes, target resolution, log keys."""

from __future__ import annotations

import time

import pytest

from bpi_vif_manager.models import WiredClientStatus
from bpi_vif_manager.webapp.session import SessionError
from tests.test_web_api import make_client, wait_job  # noqa: F401
from tests.test_web_simulation import FakeSsh, poll_output
from tests.web_fakes import FakeWirelessManager

# Every session that connected during a test is registered here so the
# teardown can kill its simulation poll thread even after monkeypatch
# reverts (otherwise leaked threads run real ssh every 2 s for the rest
# of the suite).
_sessions: list = []


@pytest.fixture(autouse=True)
def _stop_simulations_after_test():
    yield
    for s in _sessions:
        sim = s.simulation
        if sim is not None and sim.running:
            sim._running = False  # bypass ssh: deterministic thread death
            sim._wake.set()
            if sim._thread is not None:
                sim._thread.join(timeout=5)
    _sessions.clear()


def connect(client) -> None:
    body = client.post(
        "/api/connect", json={"host": "h", "username": "root", "password": "p"}
    ).json()
    assert body["ok"]
    for _ in range(200):
        if client.get("/api/state").json()["data"]["connected"]:
            _sessions.append(client.session_under_test)
            return
        time.sleep(0.01)
    raise AssertionError("not connected")


def use_fake_ssh(monkeypatch):
    fs = FakeSsh()
    monkeypatch.setattr("bpi_vif_manager.webapp.simulation.ssh_exec", fs)
    return fs


def give_wired_clients(client, specs):
    s = client.session_under_test
    s.wired_manager.statuses = [
        WiredClientStatus(index=i, macaddr="02:00:00:00:00:01", vlan_id=None, ip_address=ip)
        for i, ip in specs
    ]


SIM_URL = "http://mirror/f"


def test_start_all_resolves_targets(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2"), (1, ""), (2, "10.0.0.4")])
    body = client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    ).json()
    assert body["ok"]
    assert body["data"]["started"] == 2
    assert body["data"]["skipped"] == 1


def test_start_while_running_rejected(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    payload = {"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"}
    assert client.post("/api/simulation/start", json=payload).json()["ok"]
    second = client.post("/api/simulation/start", json=payload).json()
    assert second["ok"] is False
    assert second["error"]["code"] == "sim_busy"


def test_unknown_type_rejected(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    body = client.post(
        "/api/simulation/start",
        json={"type": "video", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    ).json()
    assert body["ok"] is False
    assert body["error"]["code"] == "sim_unknown_type"


def test_simulation_status_endpoint(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    fake = use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    status = client.get("/api/simulation/status").json()["data"]
    assert status == {"running": False, "rows": []}
    client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    )
    status = client.get("/api/simulation/status").json()["data"]
    assert status["running"] is True
    row = status["rows"][0]
    assert set(row) == {"index", "iface", "mac", "ip", "state", "bytes", "speed_bps"}
    assert row["iface"] == "wcl0"
    assert row["mac"] == "02:00:00:00:00:01"
    assert row["state"] == "running"
    fake.poll_output = poll_output({"wcl0": 10}, {0: 0})
    client.session_under_test.simulation._tick(now=100.0)
    status = client.get("/api/simulation/status").json()["data"]
    assert status["running"] is False
    assert status["rows"][0]["state"] == "success"


def test_sim_started_log_in_history(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    )
    texts = [e["text"] for e in client.session_under_test.events.history()]
    assert any("Simulation started" in t for t in texts)


def test_stop_endpoint(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    fake = use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2"), (1, "10.0.0.3")])
    client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    )
    body = client.post("/api/simulation/stop").json()
    assert body["ok"] and body["data"]["stopped"] == 2
    assert any(c.startswith("while read") for c in fake.calls)


def test_internal_error_returns_envelope(monkeypatch):
    """Unexpected SSH failures must not surface as bare HTTP 500."""
    client = make_client(monkeypatch)
    connect(client)
    fake = use_fake_ssh(monkeypatch)
    fake.fail_launch = True
    give_wired_clients(client, [(0, "10.0.0.2")])
    body = client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    ).json()
    assert body["ok"] is False
    assert body["error"]["message"]


def test_reconnect_stops_running_simulation(monkeypatch):
    """A second _on_connected (LAN-IP-change success path) must stop the old
    simulation before replacing it — otherwise its poll thread and device
    downloads become unstoppable while it keeps publishing phantom progress."""
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    )
    s = client.session_under_test
    old = s.simulation
    assert old is not None and old.running
    m2 = FakeWirelessManager()
    s._on_connected(m2, m2.get_radios(), "h2", "root", "pw")
    assert old.running is False  # stopped, not orphaned
    assert s.simulation is not old  # replaced by a fresh idle instance
    assert s.simulation.running is False


def test_lan_ip_refused_while_simulation_running(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    )
    s = client.session_under_test
    with pytest.raises(SessionError, match="Stop capture"):
        s.apply_lan_ip("10.9.9.9")


def test_last_host_persisted_and_returned(monkeypatch, tmp_path):
    """The last-entered BPi address is remembered (feedback #1)."""
    from bpi_vif_manager.webapp import i18n as web_i18n

    monkeypatch.setattr(web_i18n, "config_path", lambda: tmp_path / "cfg.json")
    client = make_client(monkeypatch)
    body = client.post(
        "/api/connect", json={"host": "192.168.199.1", "username": "root", "password": ""}
    ).json()
    wait_job(client, body["data"]["job_id"])
    state = client.get("/api/state").json()["data"]
    assert state["last_host"] == "192.168.199.1"
    # persisted: a fresh session instance reads it back from the config file
    assert web_i18n.load_last_host() == "192.168.199.1"


def test_delete_finished_row(monkeypatch):
    """Terminal rows can be removed from the progress table (feedback #2)."""
    client = make_client(monkeypatch)
    connect(client)
    fake = use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    )
    fake.poll_output = poll_output({"wcl0": 10}, {0: 0})
    client.session_under_test.simulation._tick(now=100.0)  # -> success
    body = client.post("/api/simulation/row/delete", json={"index": 0}).json()
    assert body["ok"] and body["data"]["deleted"] is True
    assert client.get("/api/simulation/status").json()["data"]["rows"] == []


def test_delete_running_row_refused(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    )
    body = client.post("/api/simulation/row/delete", json={"index": 0}).json()
    assert body["ok"] and body["data"]["deleted"] is False
    assert len(client.get("/api/simulation/status").json()["data"]["rows"]) == 1


def test_simulation_start_ensures_policy_routes(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    give_wired_clients(client, [(0, "10.0.0.2")])
    body = client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    ).json()
    assert body["ok"]
    assert client.session_under_test.wired_manager.policy_route_calls == 1


def test_simulation_start_survives_policy_route_error(monkeypatch):
    client = make_client(monkeypatch)
    connect(client)
    use_fake_ssh(monkeypatch)
    wm = client.session_under_test.wired_manager
    wm.policy_route_error = RuntimeError("boom")
    give_wired_clients(client, [(0, "10.0.0.2")])
    body = client.post(
        "/api/simulation/start",
        json={"type": "download", "url": SIM_URL, "rate_limit_mbps": 1, "indices": "all"},
    ).json()
    assert body["ok"]
    assert wm.policy_route_calls == 1
