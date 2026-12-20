"""Launcher lifecycle tests: single-instance reuse and stale _MEI sweep."""

from __future__ import annotations

import sys

import pytest

from bpi_vif_manager.webapp import i18n as web_i18n
from bpi_vif_manager.webapp import launcher
from bpi_vif_manager.webapp.devices import DeviceStore
from bpi_vif_manager.webapp.fleet import FleetManager
from bpi_vif_manager.webapp.monitor import MonitorStore


@pytest.fixture(autouse=True)
def _no_log_file(monkeypatch):
    """Launcher tests must not append to the real <tool>/logs/app.log."""
    monkeypatch.setattr(launcher, "_ensure_logging", lambda: None)


def test_reuse_opens_browser_and_skips_server(monkeypatch):
    opened = []
    monkeypatch.setattr(launcher, "find_running_instance", lambda host: "http://127.0.0.1:8765")
    monkeypatch.setattr(launcher, "_open_browser", lambda url: opened.append(url))

    def _explode(*args, **kwargs):
        raise AssertionError("uvicorn.Server must not be constructed on reuse")

    monkeypatch.setattr(launcher.uvicorn, "Server", _explode)

    assert launcher.main([]) is None
    assert opened == ["http://127.0.0.1:8765"]


def test_explicit_port_skips_probe(monkeypatch, capsys):
    def _probe_must_not_run(host):
        raise AssertionError("probe must be skipped when --port is explicit")

    monkeypatch.setattr(launcher, "find_running_instance", _probe_must_not_run)
    monkeypatch.setattr(launcher, "find_free_port", lambda host, start, tries=20: start)

    launcher.main(["--port", "9123", "--url-only"])

    assert "9123" in capsys.readouterr().out


def test_url_only_prints_existing_url(monkeypatch, capsys):
    monkeypatch.setattr(launcher, "find_running_instance", lambda host: "http://127.0.0.1:8766")

    assert launcher.main(["--url-only"]) is None

    assert capsys.readouterr().out.strip() == "http://127.0.0.1:8766"


def test_sweep_only_when_frozen(monkeypatch, tmp_path):
    sweeps = []
    monkeypatch.setattr(launcher, "sweep_stale_mei_dirs", lambda d: sweeps.append(d) or [])
    monkeypatch.setattr(launcher, "tool_folder", lambda: tmp_path)
    monkeypatch.setattr(launcher, "_ensure_logging", lambda: None)
    monkeypatch.setattr(launcher, "find_running_instance", lambda host: None)
    monkeypatch.setattr(launcher, "find_free_port", lambda host, start, tries=20: start)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    launcher.main(["--port", "9124", "--url-only"])
    assert sweeps == [tmp_path]

    sweeps.clear()
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    launcher.main(["--port", "9125", "--url-only"])
    assert sweeps == []


def test_no_instance_starts_server(monkeypatch, tmp_path):
    probe_calls = []
    runs = []
    created = []
    fleet_probe_hosts: list[str] = []
    stores: list[DeviceStore] = []
    monitor_stores: list[MonitorStore] = []
    monitor_samplers: list = []

    def _probe(host):
        probe_calls.append(host)
        return None

    def _offline_probe(host):
        # Never dial a real router from this unit test; the tmp inventory is empty.
        fleet_probe_hosts.append(host)
        return False

    def _tmp_store():
        # Isolated inventory: the test must never read the user's real
        # ~/.bpi-fleet/devices.json (or a corrupt one) nor probe its hosts.
        store = DeviceStore(
            path=tmp_path / "devices.json",
            encrypt=lambda password: "enc:" + password,
            decrypt=lambda cipher: cipher.removeprefix("enc:"),
        )
        stores.append(store)
        return store

    def _tmp_fleet(events, jobs, store):
        return FleetManager(events, jobs, store, probe=_offline_probe)

    def _tmp_monitor_store():
        # Isolate monitor SQLite too: never open the user's real
        # ~/.bpi-fleet/monitor.sqlite from this unit test.
        store = MonitorStore(tmp_path / "monitor.sqlite")
        monitor_stores.append(store)
        return store

    class _FakeSampler:
        def __init__(self, fleet, store):
            self.fleet = fleet
            self.store = store
            self.started = False
            self.stopped = False
            monitor_samplers.append(self)

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

    class FakeServer:
        def __init__(self, config):
            created.append(config)

        def run(self):
            runs.append(self)

    monkeypatch.setattr(web_i18n, "config_path", lambda: tmp_path / "bpi-vif-manager.json")
    monkeypatch.setattr(launcher, "DeviceStore", _tmp_store)
    monkeypatch.setattr(launcher, "FleetManager", _tmp_fleet)
    monkeypatch.setattr(launcher, "MonitorStore", _tmp_monitor_store)
    monkeypatch.setattr(launcher, "MonitorSampler", _FakeSampler)
    monkeypatch.setattr(launcher, "find_running_instance", _probe)
    monkeypatch.setattr(launcher.uvicorn, "Server", FakeServer)
    monkeypatch.setattr(launcher, "find_free_port", lambda host, start, tries=20: start)

    assert launcher.main(["--no-browser"]) is None

    assert probe_calls == ["127.0.0.1"]
    assert len(created) == 1
    assert len(runs) == 1
    # The fleet was wired to the tmp inventory and never probed any host.
    assert len(stores) == 1
    assert stores[0].path == tmp_path / "devices.json"
    assert fleet_probe_hosts == []
    assert len(monitor_stores) == 1
    assert monitor_stores[0].path == tmp_path / "monitor.sqlite"
    assert len(monitor_samplers) == 1
    assert monitor_samplers[0].started is True
    assert monitor_samplers[0].stopped is True
    monitor_stores[0].close()
