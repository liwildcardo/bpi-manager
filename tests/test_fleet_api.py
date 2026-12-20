"""Fleet-level and device-scoped REST API tests (Task 3).

The fleet itself is real (EventBus / JobManager / DeviceStore(tmp_path) /
FleetManager); only the device layer (UbusClient, WirelessManager,
WiredManager) is faked. Every test drives the HTTP API, so the URL layout,
envelopes, job ids and password redaction are pinned end to end.
"""

from __future__ import annotations

import json
import subprocess as sp
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import bpi_vif_manager.webapp.fleet as fleet_mod
from bpi_vif_manager.webapp import device_api as device_api_mod
from bpi_vif_manager.webapp import i18n
from bpi_vif_manager.webapp import session as session_mod
from bpi_vif_manager.webapp.app import create_app
from bpi_vif_manager.webapp.devices import DeviceStore
from bpi_vif_manager.webapp.events import EventBus
from bpi_vif_manager.webapp.fleet import FleetManager
from bpi_vif_manager.webapp.jobs import JobManager
from tests.web_fakes import FakeUbusClient, FakeWiredManager, FakeWirelessManager

PASSWORD = "s3cret-pass"


class RecordingUbusClient(FakeUbusClient):
    """FakeUbusClient that remembers which hosts were dialled and with what login."""

    logins: list[tuple[str, str]] = []
    hosts: list[str] = []

    def __init__(self, host: str = "192.168.1.1", port: int = 80, logged_in: bool = True) -> None:
        super().__init__(host=host, port=port, logged_in=logged_in)
        type(self).hosts.append(host)

    def login(self, username: str, password: str) -> bool:
        type(self).logins.append((username, password))
        return super().login(username, password)


class Api:
    """Bundle handed to tests: client + real fleet + the one fixed device."""

    def __init__(
        self,
        client: TestClient,
        fleet: FleetManager,
        device_id: str,
        online: dict[str, bool],
        probes: list[str],
    ) -> None:
        self.client = client
        self.fleet = fleet
        self.device_id = device_id
        self.base = f"/api/devices/{device_id}"
        self.online = online
        self.probes = probes


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path, monkeypatch):
    """Never read/write the real ~/.bpi-vif-manager.json from these tests."""
    monkeypatch.setattr(i18n, "config_path", lambda: tmp_path / "bpi-vif-manager.json")


@pytest.fixture
def api(monkeypatch, tmp_path) -> Api:
    events = EventBus()
    jobs = JobManager(events)
    store = DeviceStore(
        path=tmp_path / "devices.json",
        # A fake codec whose output never contains the plaintext (real DPAPI
        # ciphertext does not either), so on-disk redaction can be asserted.
        encrypt=lambda password: "enc:" + password.encode("utf-8").hex(),
        decrypt=lambda cipher: bytes.fromhex(cipher.removeprefix("enc:")).decode("utf-8"),
    )
    online = {"online": False}
    probes: list[str] = []

    def probe(host: str) -> bool:
        probes.append(host)
        return online["online"]

    fleet = FleetManager(events, jobs, store, probe=probe)
    monkeypatch.setattr(session_mod, "WirelessManager", FakeWirelessManager)
    monkeypatch.setattr(session_mod, "WiredManager", FakeWiredManager)
    monkeypatch.setattr(session_mod, "UbusClient", RecordingUbusClient)
    # FleetManager.test_connection uses its own module-level imports.
    monkeypatch.setattr(fleet_mod, "UbusClient", RecordingUbusClient)
    monkeypatch.setattr(fleet_mod, "WirelessManager", FakeWirelessManager)
    monkeypatch.setattr(RecordingUbusClient, "logins", [])
    monkeypatch.setattr(RecordingUbusClient, "hosts", [])

    client = TestClient(create_app(fleet))
    body = client.post(
        "/api/devices",
        json={"host": "192.168.1.1", "username": "root", "password": PASSWORD, "name": "lab"},
    ).json()
    assert body["ok"] is True, body
    return Api(client, fleet, body["data"]["id"], online, probes)


def wait_job(client: TestClient, job_id: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    data: dict = {}
    while time.time() < deadline:
        body = client.get(f"/api/jobs/{job_id}").json()
        assert body["ok"], body
        data = body["data"]
        if data["state"] in ("done", "error"):
            return data
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} stuck: {data}")


def connect(api: Api) -> dict:
    """Connect the fixed device with its stored credentials (no request body)."""
    body = api.client.post(f"{api.base}/connect").json()
    assert body["ok"] is True, body
    job = wait_job(api.client, body["data"]["job_id"])
    assert job["state"] == "done", job
    return job


# ---------------------------------------------------------------------------
# Fleet state / scope / online cache
# ---------------------------------------------------------------------------


def test_fleet_state_shape(api):
    body = api.client.get("/api/fleet/state").json()
    assert body["ok"] is True
    data = body["data"]
    assert data["scope"] == [api.device_id]
    assert data["language"] in ("en", "zh")
    device = data["devices"][0]
    assert device["id"] == api.device_id
    assert device["name"] == "lab"
    assert device["online"] is False
    assert device["connected"] is False
    # state_snapshot() is cache-only: serving state must never probe.
    assert api.probes == []


def test_fleet_state_and_list_report_cached_online(api):
    api.online["online"] = True
    api.fleet.refresh_online()
    state = api.client.get("/api/fleet/state").json()["data"]
    assert state["devices"][0]["online"] is True
    listed = api.client.get("/api/devices").json()["data"]
    assert listed[0]["online"] is True
    # Reading the cached views must not trigger another probe.
    assert api.probes == ["192.168.1.1"]


def test_scope_roundtrip(api):
    body = api.client.post("/api/fleet/scope", json={"ids": [api.device_id]}).json()
    assert body == {"ok": True, "data": [api.device_id]}
    state = api.client.get("/api/fleet/state").json()["data"]
    assert state["scope"] == [api.device_id]


def test_scope_drops_unknown_and_duplicate_ids(api):
    other = api.client.post("/api/devices", json={"host": "10.0.0.2"}).json()["data"]["id"]
    body = api.client.post(
        "/api/fleet/scope",
        json={"ids": [other, "ghost", other, api.device_id]},
    ).json()
    assert body["ok"] is True
    assert body["data"] == [other, api.device_id]
    assert api.client.get("/api/fleet/state").json()["data"]["scope"] == [other, api.device_id]


# ---------------------------------------------------------------------------
# Device inventory + password redaction
# ---------------------------------------------------------------------------


def test_add_device_response_never_contains_password(api, tmp_path):
    secret = "nobody-should-see-this-pw"
    created = api.client.post(
        "/api/devices",
        json={"host": "10.0.0.9", "username": "admin", "password": secret, "name": "new"},
    )
    assert created.status_code == 200
    assert secret not in created.text
    assert created.json() == {
        "ok": True,
        "data": {
            "id": created.json()["data"]["id"],
            "host": "10.0.0.9",
            "username": "admin",
            "name": "new",
            "online": False,
        },
    }
    new_id = created.json()["data"]["id"]
    assert secret not in api.client.get("/api/devices").text
    assert secret not in api.client.get("/api/fleet/state").text
    patched = api.client.patch(f"/api/devices/{new_id}", json={"name": "renamed"})
    assert secret not in patched.text
    assert secret not in json.dumps(api.fleet.events.history())
    assert secret not in (tmp_path / "devices.json").read_text(encoding="utf-8")
    # The password is still stored (encrypted) and usable later.
    assert api.fleet.store.password_of(api.fleet.get(new_id)) == secret


def test_add_device_defaults(api):
    created = api.client.post("/api/devices", json={"host": "10.0.0.8"}).json()
    assert created["ok"] is True, created
    assert created["data"]["host"] == "10.0.0.8"
    assert created["data"]["username"] == "root"
    assert created["data"]["name"] == ""
    assert set(created["data"]) == {"id", "host", "username", "name", "online"}
    assert api.fleet.store.password_of(api.fleet.get(created["data"]["id"])) == ""


def test_add_duplicate_host_returns_error_envelope(api):
    body = api.client.post(
        "/api/devices", json={"host": " 192.168.1.1 ", "username": "root", "password": "x"}
    ).json()
    assert body["ok"] is False
    assert body["error"]["message"]
    assert len(api.client.get("/api/devices").json()["data"]) == 1


def test_list_and_patch_device_partial_update(api):
    listed = api.client.get("/api/devices").json()
    assert listed == {
        "ok": True,
        "data": [
            {
                "id": api.device_id,
                "host": "192.168.1.1",
                "username": "root",
                "name": "lab",
                "online": False,
            }
        ],
    }
    patched = api.client.patch(api.base, json={"name": "renamed"}).json()
    assert patched["ok"] is True, patched
    # Only the provided field changes; the response shape stays the same.
    assert patched["data"] == {
        "id": api.device_id,
        "host": "192.168.1.1",
        "username": "root",
        "name": "renamed",
        "online": False,
    }
    state = api.client.get("/api/fleet/state").json()["data"]
    assert state["devices"][0]["name"] == "renamed"
    assert state["devices"][0]["host"] == "192.168.1.1"


def test_patch_device_rotates_host_and_stored_password(api):
    new_password = "rotated-secret"
    patched = api.client.patch(
        api.base,
        json={"host": " 192.168.1.50 ", "password": new_password},
    ).json()
    assert patched["ok"] is True, patched
    assert patched["data"]["host"] == "192.168.1.50"
    assert patched["data"]["username"] == "root"
    assert new_password not in json.dumps(patched)
    assert PASSWORD not in json.dumps(patched)

    connect(api)
    # Connect dialled the patched host with the rotated password.
    assert RecordingUbusClient.hosts == ["192.168.1.50"]
    assert RecordingUbusClient.logins == [("root", new_password)]


def test_remove_device_returns_job_and_prunes_inventory(api):
    body = api.client.delete(api.base).json()
    assert body["ok"] is True
    assert set(body["data"]) == {"job_id"}
    job = wait_job(api.client, body["data"]["job_id"])
    assert job["state"] == "done", job
    assert job["kind"] == "remove_device"
    assert job["device_id"] == api.device_id
    assert job["result"] == {"removed": api.device_id}
    assert api.client.get("/api/devices").json()["data"] == []
    state = api.client.get("/api/fleet/state").json()["data"]
    assert state["devices"] == []
    assert state["scope"] == []
    gone = api.client.get(f"{api.base}/state").json()
    assert gone["ok"] is False
    assert gone["error"]["code"] == "not_found"


def test_device_test_route_returns_job(api):
    body = api.client.post(
        "/api/devices/test",
        json={"host": "10.9.9.9", "username": "admin", "password": "try-me"},
    ).json()
    assert body["ok"] is True
    assert set(body["data"]) == {"job_id"}
    job = wait_job(api.client, body["data"]["job_id"])
    assert job["state"] == "done", job
    assert job["kind"] == "test_connection"
    assert job["result"] == {"radios": 2}
    assert RecordingUbusClient.hosts == ["10.9.9.9"]
    assert RecordingUbusClient.logins == [("admin", "try-me")]
    # Probing a candidate host never adds it to the inventory.
    assert [d["host"] for d in api.client.get("/api/devices").json()["data"]] == ["192.168.1.1"]


# ---------------------------------------------------------------------------
# Device-scoped routes: resolution, connect, state, system info
# ---------------------------------------------------------------------------


def test_unknown_device_404_envelope(api):
    # The "404" is the envelope's not_found code; like the unknown-job route,
    # the HTTP status stays 200 and the failure is carried in the envelope.
    resp = api.client.get("/api/devices/nope/state")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "not_found"
    assert body["error"]["message"]


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("post", "/connect", {}),
        ("post", "/disconnect", {}),
        ("get", "/state", {}),
        ("get", "/system/info", {}),
        ("post", "/system/fan", {"json": {"mode": "auto"}}),
        ("post", "/system/lan-ip", {"json": {"ip": "10.0.0.1"}}),
        (
            "post",
            "/system/packages",
            {"files": [("files", ("pkg.apk", b"\x00\x01", "application/octet-stream"))]},
        ),
        ("get", "/scan", {"params": {"radio": "radio0"}}),
        (
            "post",
            "/vifs",
            {"json": {"radio_name": "radio0", "ssid": "x", "bssid": "aa:bb:cc:dd:ee:ff"}},
        ),
        ("post", "/vifs/delete", {"json": {"indices": [0]}}),
        ("post", "/vifs/reconnect", {"json": {"indices": [0]}}),
        ("post", "/vifs/refresh", {}),
        ("get", "/vifs/status", {}),
        ("post", "/wired", {"json": {"count": 1}}),
        ("post", "/wired/delete", {"json": {"indices": [0]}}),
        ("post", "/wired/refresh", {}),
        ("get", "/wired/status", {}),
        ("post", "/poll/interval", {"json": {"target": "vif", "seconds": 3}}),
        ("post", "/capture/start", {"json": {"save_dir": "", "bands": {}}}),
        ("post", "/capture/stop", {"json": {}}),
        ("get", "/capture/status", {}),
        ("post", "/simulation/start", {"json": {"url": "http://mirror/f", "indices": "all"}}),
        ("post", "/simulation/stop", {"json": {}}),
        ("get", "/simulation/status", {}),
        ("post", "/simulation/row/delete", {"json": {"index": 0}}),
    ],
)
def test_unknown_device_not_found_on_every_device_route(api, method, path, kwargs):
    resp = getattr(api.client, method)(f"/api/devices/nope{path}", **kwargs)
    body = resp.json()
    assert body["ok"] is False, (path, body)
    assert body["error"]["code"] == "not_found", (path, body)


@pytest.mark.parametrize(
    ("method", "kwargs"),
    [("patch", {"json": {"name": "x"}}), ("delete", {})],
)
def test_unknown_device_not_found_on_inventory_mutations(api, method, kwargs):
    resp = getattr(api.client, method)("/api/devices/nope", **kwargs)
    body = resp.json()
    assert body["ok"] is False, body
    assert body["error"]["code"] == "not_found", body


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/state", {}),
        ("post", "/api/connect", {}),
        ("post", "/api/disconnect", {}),
        ("get", "/api/system/info", {}),
        ("get", "/api/vifs/status", {}),
        ("post", "/api/vifs/delete", {"json": {"indices": [0]}}),
        ("get", "/api/simulation/status", {}),
        ("post", "/api/simulation/start", {"json": {"url": "http://mirror/f"}}),
    ],
)
def test_old_unprefixed_device_routes_are_gone(api, method, path, kwargs):
    """The old single-device URLs moved under /api/devices/{id}; none are served."""
    resp = getattr(api.client, method)(path, **kwargs)
    assert resp.status_code in (404, 405), (path, resp.status_code)


def test_connect_uses_stored_credentials(api):
    job = connect(api)
    assert job["kind"] == "connect"
    assert job["device_id"] == api.device_id
    assert job["result"] == {"radios": 2}
    # No connect body exists: host, username and password came from the store.
    assert RecordingUbusClient.hosts == ["192.168.1.1"]
    assert RecordingUbusClient.logins == [("root", PASSWORD)]
    state = api.client.get("/api/fleet/state").json()["data"]
    device = state["devices"][0]
    assert device["id"] == api.device_id
    assert device["connected"] is True
    scoped = api.client.get(f"{api.base}/state").json()
    assert scoped["ok"] is True
    assert scoped["data"]["device_id"] == api.device_id
    assert scoped["data"]["connected"] is True


def test_device_scoped_system_route(api):
    connect(api)
    body = api.client.get(f"{api.base}/system/info").json()
    assert body["ok"] is True
    assert body["data"]["board"]["model"] == "BPI-R3-Mini"
    assert body["data"]["temperatures"]["cpu"] == 45.0
    assert body["data"]["fan"]["visible"] is False


def test_upload_job_carries_device_id(api, monkeypatch):
    from bpi_vif_manager.webapp import ops as ops_mod

    fake_cp = lambda *a, **k: sp.CompletedProcess(  # noqa: E731
        args="", returncode=0, stdout="", stderr=""
    )
    monkeypatch.setattr(ops_mod, "upload_file", fake_cp)
    monkeypatch.setattr(ops_mod, "ssh_exec", fake_cp)
    connect(api)
    body = api.client.post(
        f"{api.base}/system/packages",
        files=[("files", ("libpcap.apk", b"\x00\x01", "application/octet-stream"))],
    ).json()
    assert body["ok"] is True, body
    assert body["data"]["files"] == ["libpcap.apk"]
    job = wait_job(api.client, body["data"]["job_id"])
    assert job["state"] == "done", job
    assert job["kind"] == "install_packages"
    assert job["device_id"] == api.device_id


def test_upload_duplicate_basenames_keep_both_files_and_clean_tempdir(api, monkeypatch):
    """M13: same-named uploads are disambiguated, not overwritten; tmpdir is removed."""
    from bpi_vif_manager.webapp import ops as ops_mod

    fake_cp = lambda *a, **k: sp.CompletedProcess(  # noqa: E731
        args="", returncode=0, stdout="", stderr=""
    )
    seen: list[tuple[str, str, bytes]] = []

    def fake_upload(host, username, src, dst):
        seen.append((src, dst, Path(src).read_bytes()))
        return fake_cp()

    monkeypatch.setattr(ops_mod, "upload_file", fake_upload)
    monkeypatch.setattr(ops_mod, "ssh_exec", fake_cp)
    connect(api)
    body = api.client.post(
        f"{api.base}/system/packages",
        files=[
            ("files", ("libpcap.apk", b"\x00one", "application/octet-stream")),
            ("files", ("libpcap.apk", b"\x00two", "application/octet-stream")),
        ],
    ).json()
    assert body["ok"] is True, body
    assert body["data"]["files"] == ["libpcap.apk", "libpcap-2.apk"]
    job = wait_job(api.client, body["data"]["job_id"])
    assert job["state"] == "done", job
    assert [Path(src).name for src, _, _ in seen] == ["libpcap.apk", "libpcap-2.apk"]
    assert [dst for _, dst, _ in seen] == ["/tmp/libpcap.apk", "/tmp/libpcap-2.apk"]
    # Both files existed with their own content when the job read them.
    assert [data for _, _, data in seen] == [b"\x00one", b"\x00two"]
    tmpdir = Path(seen[0][0]).parent
    assert not tmpdir.exists()  # cleaned in the job's finally


def test_upload_failure_before_job_submit_removes_tempdir(api, monkeypatch, tmp_path):
    """M13: a write error before job submit must not leak the upload temp dir."""
    made: list[Path] = []

    def fake_mkdtemp(prefix="tmp"):
        path = tmp_path / f"{prefix}{len(made)}"
        path.mkdir()
        made.append(path)
        return str(path)

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(device_api_mod.tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(device_api_mod.shutil, "copyfileobj", boom)
    body = api.client.post(
        f"{api.base}/system/packages",
        files=[("files", ("libpcap.apk", b"\x00one", "application/octet-stream"))],
    ).json()
    assert body["ok"] is False
    assert "disk full" in body["error"]["message"]
    assert len(made) == 1 and not made[0].exists()
    assert api.fleet.jobs.active_jobs() == []


# ---------------------------------------------------------------------------
# Fleet-wide actions: language, manual disconnect vs lifeline
# ---------------------------------------------------------------------------


def test_language_route_updates_fleet_and_sessions(api):
    api.client.get(f"{api.base}/state")  # create the session before switching
    body = api.client.post("/api/language", json={"lang": "zh"}).json()
    assert body == {"ok": True, "data": {"language": "zh"}}
    state = api.client.get("/api/fleet/state").json()["data"]
    assert state["language"] == "zh"
    assert state["devices"][0]["language"] == "zh"
    scoped = api.client.get(f"{api.base}/state").json()["data"]
    assert scoped["language"] == "zh"


def test_disconnect_uses_fleet_and_blocks_lifeline(api):
    connect(api)
    api.online["online"] = True
    body = api.client.post(f"{api.base}/disconnect").json()
    assert body == {"ok": True, "data": None}
    assert api.client.get(f"{api.base}/state").json()["data"]["connected"] is False

    # A manual disconnect marks the device off: the lifeline must not reconnect
    # it even though the probe now says online.
    api.fleet.lifeline_tick()
    assert api.client.get(f"{api.base}/state").json()["data"]["connected"] is False
    assert len(RecordingUbusClient.logins) == 1

    # An explicit connect clears the manual-off mark.
    connect(api)
    assert api.client.get(f"{api.base}/state").json()["data"]["connected"] is True
    assert len(RecordingUbusClient.logins) == 2
