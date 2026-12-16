"""Tests for instance discovery and stale _MEI sweep helpers."""

from __future__ import annotations

import json
import shutil
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from bpi_vif_manager.webapp.single_instance import (
    APP_ID,
    find_running_instance,
    probe_instance,
    sweep_stale_mei_dirs,
)


class PingHandler(BaseHTTPRequestHandler):
    """Minimal /api/ping server with a configurable identity payload."""

    payload: dict = {}

    def do_GET(self):
        if self.path == "/api/ping":
            body = json.dumps(self.payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


def start_ping_server(payload: dict) -> tuple[HTTPServer, int]:
    PingHandler.payload = payload
    server = HTTPServer(("127.0.0.1", 0), PingHandler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def stop_server(server: HTTPServer) -> None:
    server.shutdown()
    server.server_close()


def test_probe_true_and_url_on_matching_identity():
    server, port = start_ping_server({"ok": True, "data": {"app": APP_ID}})
    try:
        assert probe_instance("127.0.0.1", port) is True
        assert find_running_instance("127.0.0.1", [port]) == f"http://127.0.0.1:{port}"
    finally:
        stop_server(server)


def test_probe_false_on_other_identity():
    server, port = start_ping_server({"ok": True, "data": {"app": "other-app"}})
    try:
        assert probe_instance("127.0.0.1", port) is False
        assert find_running_instance("127.0.0.1", [port]) is None
    finally:
        stop_server(server)


def test_probe_false_when_refused():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert probe_instance("127.0.0.1", port) is False


def test_sweep_removes_unlocked_mei_dirs(tmp_path: Path):
    (tmp_path / "_MEIdead").mkdir()
    (tmp_path / "keepme").mkdir()
    (tmp_path / "_MEInotdir").write_text("x")

    removed = sweep_stale_mei_dirs(tmp_path)

    assert removed == ["_MEIdead"]
    assert not (tmp_path / "_MEIdead").exists()
    assert (tmp_path / "keepme").is_dir()
    assert (tmp_path / "_MEInotdir").is_file()


def test_sweep_skips_locked_dirs(tmp_path: Path, monkeypatch):
    (tmp_path / "_MEIlive").mkdir()
    (tmp_path / "_MEIdead").mkdir()
    real_rmtree = shutil.rmtree

    def fake_rmtree(path, *args, **kwargs):
        if Path(path).name == "_MEIlive":
            raise PermissionError(f"locked: {path}")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr("bpi_vif_manager.webapp.single_instance.shutil.rmtree", fake_rmtree)

    removed = sweep_stale_mei_dirs(tmp_path)

    assert removed == ["_MEIdead"]
    assert (tmp_path / "_MEIlive").is_dir()
