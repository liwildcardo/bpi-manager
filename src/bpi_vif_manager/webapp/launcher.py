"""Entry point for the web tool: start the local server and open a browser.

Packaged with PyInstaller as the double-click ``.exe``:

* binds 127.0.0.1 only (local single-user tool)
* default port 8765, auto-increments when busy
* opens the default browser shortly after startup
* ``POST /api/shutdown`` or Ctrl+C runs device cleanup (residual VIFs /
  wired clients / wan marker) before exit
"""

from __future__ import annotations

import argparse
import atexit
import os
import socket
import sys
import threading
import webbrowser

import uvicorn

from bpi_vif_manager.webapp.app import create_app
from bpi_vif_manager.webapp.devices import DeviceStore
from bpi_vif_manager.webapp.events import EventBus
from bpi_vif_manager.webapp.fleet import FleetManager
from bpi_vif_manager.webapp.jobs import JobManager
from bpi_vif_manager.webapp.localfs import logs_dir, tool_folder
from bpi_vif_manager.webapp.monitor import MonitorSampler, MonitorStore
from bpi_vif_manager.webapp.single_instance import (
    find_running_instance,
    sweep_stale_mei_dirs,
)


def _show_url_dialog(url: str) -> None:
    """Last resort for the windowed exe: surface the URL in a native dialog."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            0,
            f"浏览器未能自动打开，请手动在浏览器中访问 / Open manually in your browser:\n\n{url}",
            "VIFLEET",
            0x40,  # MB_ICONINFORMATION
        )
    except Exception:  # noqa: BLE001 - dialog is best-effort only
        pass


def _open_browser(url: str) -> bool:
    """Open the UI in the default browser; never leave the user without a URL.

    ``webbrowser.open`` can fail (no handler) or hand off to a browser
    instance that rejects the request (e.g. an already-running elevated
    Edge shows its own integrity dialog and the tab never opens). We cannot
    detect the latter, but every failure path now surfaces the URL instead
    of silently doing nothing.
    """
    try:
        if webbrowser.open(url):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        os.startfile(url)  # noqa: S606 - local loopback URL
        return True
    except Exception:  # noqa: BLE001
        pass
    _show_url_dialog(url)
    return False


class _LogTee:
    """Writes go to the original console stream (when any) and the log file."""

    def __init__(self, stream: object | None, log: object) -> None:
        self._stream = stream
        self._log = log

    def write(self, text: str) -> int:
        if self._stream is not None:
            try:
                self._stream.write(text)  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - logging must never break the tool
                pass
        try:
            self._log.write(text)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
        return len(text)

    def flush(self) -> None:
        for target in (self._stream, self._log):
            if target is None:
                continue
            try:
                target.flush()  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True


def _ensure_logging() -> None:
    """Send stdout/stderr to ``<tool folder>/logs/app.log`` (mirroring to console).

    The windowed exe has no console (PyInstaller replaces stdio with a
    NullWriter), so the log file is the only place to diagnose a failed start.
    In source runs the console stays attached AND every line is mirrored to
    the same log file. Logs live beside the tool, never in the user's home.
    """
    try:
        # Line-buffered: a log line must reach the file even if the process
        # hangs or is killed (block buffering would hold it in memory).
        log = open(logs_dir() / "app.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        if not getattr(sys, "frozen", False) and sys.stdout is not None:
            return  # tool folder not writable: keep the console, never crash
        log = open(os.devnull, "w")  # noqa: SIM115
    sys.stdout = _LogTee(sys.stdout, log)  # type: ignore[assignment]
    sys.stderr = _LogTee(sys.stderr, log)  # type: ignore[assignment]


def find_free_port(host: str, start: int, tries: int = 20) -> int:
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
            return port
    raise SystemExit(f"No free TCP port in {start}..{start + tries - 1}")


def main(argv: list[str] | None = None) -> None:
    _ensure_logging()
    if getattr(sys, "frozen", False):
        # Best-effort: delete _MEI* leftovers of crashed/force-killed runs.
        # A live instance keeps its files locked, so failure means "running".
        sweep_stale_mei_dirs(tool_folder())
    parser = argparse.ArgumentParser(description="VIFLEET (web)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="preferred port (default 8765; an explicit value skips instance reuse)",
    )
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    parser.add_argument("--url-only", action="store_true", help="print the URL and exit")
    args = parser.parse_args(argv)

    if args.port is None:
        # Double-click with no explicit port = "the user wants the tool":
        # reuse the running instance instead of piling up _MEI folders.
        existing = find_running_instance(args.host)
        if existing:
            if args.no_browser or args.url_only:
                print(existing)
            else:
                _open_browser(existing)
            return

    preferred = args.port if args.port is not None else 8765
    port = find_free_port(args.host, preferred)
    url = f"http://{args.host}:{port}"

    if args.url_only:
        print(url)
        return

    # Open the monitor store before the event bus so log events can be
    # persisted from the first publish (attach_monitor below wires the same
    # sink again; the bus ignores a failing sink).
    monitor_store = MonitorStore()
    events = EventBus(log_sink=monitor_store.insert_event)
    jobs = JobManager(events)
    store = DeviceStore()
    fleet = FleetManager(events, jobs, store)

    # Monitor: SQLite sample history + the background sampler. Attach before
    # serving so the monitor routes always see both; attach_monitor() applies
    # the persisted monitor config (if any) to the sampler.
    sampler = MonitorSampler(fleet, monitor_store)
    fleet.attach_monitor(monitor_store, sampler)

    app = create_app(fleet)

    # Start the reconnect lifeline and the monitor sampler. The lifeline's
    # immediate first tick also warms the online-probe cache off the startup
    # path (state_snapshot()/GET /api/devices only read that cache); a second
    # warm thread here would double the startup probe storm.
    fleet.start_lifeline()
    sampler.start()

    config = uvicorn.Config(
        app,
        host=args.host,
        port=port,
        log_level="warning",
        timeout_graceful_shutdown=10,  # never hang forever on a stuck cleanup
    )
    server = uvicorn.Server(config)

    def _stop_server() -> None:
        server.should_exit = True

    app.state.on_shutdown_hook = _stop_server

    def _cleanup_at_exit() -> None:
        # Covers console close / interpreter exit paths that skip /api/shutdown.
        try:
            sampler.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            fleet.shutdown_all()
        except Exception:  # noqa: BLE001
            pass

    atexit.register(_cleanup_at_exit)

    if not args.no_browser:
        threading.Timer(1.0, _open_browser, args=(url,)).start()

    print(f"VIFLEET running at {url}")
    try:
        server.run()
    finally:
        _cleanup_at_exit()


if __name__ == "__main__":
    sys.exit(main())
