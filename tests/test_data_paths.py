"""All persistent app data / logs must live beside the tool, never in the
user's home ("system") directory.

One monkeypatch of ``localfs.tool_folder`` re-roots every component because
they all resolve their default paths through ``localfs.data_dir()`` /
``localfs.logs_dir()`` at call time.
"""

from __future__ import annotations

import sys

from bpi_vif_manager.webapp import exporter, i18n, launcher, localfs
from bpi_vif_manager.webapp.devices import DeviceStore
from bpi_vif_manager.webapp.monitor import MonitorStore


def test_data_and_logs_dirs_sit_beside_the_tool(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.data_dir() == tmp_path / "data"
    assert localfs.logs_dir() == tmp_path / "logs"
    assert (tmp_path / "data").is_dir()
    assert (tmp_path / "logs").is_dir()


def test_default_paths_live_under_tool_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert DeviceStore().path == tmp_path / "data" / "devices.json"
    assert MonitorStore().path == tmp_path / "data" / "monitor.sqlite"
    assert exporter._export_dir() == tmp_path / "data" / "exports"
    assert i18n.config_path() == tmp_path / "data" / "config.json"


def test_ensure_logging_writes_beside_the_tool(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    out, err = sys.stdout, sys.stderr
    try:
        launcher._ensure_logging()
        print("hello vifleet log")
        sys.stdout.flush()
    finally:
        sys.stdout, sys.stderr = out, err
    log = tmp_path / "logs" / "app.log"
    assert log.is_file()
    assert "hello vifleet log" in log.read_text(encoding="utf-8")
