"""Launcher lifecycle tests: single-instance reuse and stale _MEI sweep."""

from __future__ import annotations

import sys

from bpi_vif_manager.webapp import launcher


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


def test_no_instance_starts_server(monkeypatch):
    probe_calls = []
    runs = []
    created = []

    def _probe(host):
        probe_calls.append(host)
        return None

    class FakeServer:
        def __init__(self, config):
            created.append(config)

        def run(self):
            runs.append(self)

    monkeypatch.setattr(launcher, "find_running_instance", _probe)
    monkeypatch.setattr(launcher.uvicorn, "Server", FakeServer)
    monkeypatch.setattr(launcher, "find_free_port", lambda host, start, tries=20: start)

    assert launcher.main(["--no-browser"]) is None

    assert probe_calls == ["127.0.0.1"]
    assert len(created) == 1
    assert len(runs) == 1
