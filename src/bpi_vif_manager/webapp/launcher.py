"""Entry point for the web tool: start the local server and open a browser.

Packaged with PyInstaller as the double-click ``.exe``:

* binds 127.0.0.1 only (local single-user tool, like the desktop app)
* default port 8765, auto-increments when busy
* opens the default browser shortly after startup
* ``POST /api/shutdown`` or Ctrl+C runs the desktop closeEvent-equivalent
  device cleanup (residual VIFs / wired clients / wan marker) before exit
"""

from __future__ import annotations

import argparse
import atexit
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from bpi_vif_manager.webapp.app import create_app
from bpi_vif_manager.webapp.events import EventBus
from bpi_vif_manager.webapp.jobs import JobManager
from bpi_vif_manager.webapp.session import DeviceSession


def _show_url_dialog(url: str) -> None:
    """Last resort for the windowed exe: surface the URL in a native dialog."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            0,
            "浏览器未能自动打开，请手动在浏览器中访问 / "
            f"Open manually in your browser:\n\n{url}",
            "BPi VIF Manager Web",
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


def _ensure_logging() -> None:
    """Windowed exe has no console: send stdout/stderr to a home log file.

    PyInstaller's windowed bootloader replaces stdio with a NullWriter (not
    ``None``), so only the ``frozen`` check reliably catches that case —
    without it the log file never appears and diagnosis is blind.
    """
    if not getattr(sys, "frozen", False) and sys.stdout is not None:
        return
    try:
        log = open(Path.home() / ".bpi-vif-manager-web.log", "a", encoding="utf-8")  # noqa: SIM115
    except OSError:
        log = open(os.devnull, "w")  # noqa: SIM115
    sys.stdout = log
    sys.stderr = log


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
    parser = argparse.ArgumentParser(description="BPi VIF Manager (web)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="preferred port (default 8765)")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    parser.add_argument("--url-only", action="store_true", help="print the URL and exit")
    args = parser.parse_args(argv)

    port = find_free_port(args.host, args.port)
    url = f"http://{args.host}:{port}"

    if args.url_only:
        print(url)
        return

    events = EventBus()
    jobs = JobManager(events)
    session = DeviceSession(events, jobs)
    session.log("INFO", "app_started")

    app = create_app(session)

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
            session.shutdown()
        except Exception:  # noqa: BLE001
            pass

    atexit.register(_cleanup_at_exit)

    if not args.no_browser:
        threading.Timer(1.0, _open_browser, args=(url,)).start()

    print(f"BPi VIF Manager Web running at {url}")
    try:
        server.run()
    finally:
        _cleanup_at_exit()


if __name__ == "__main__":
    sys.exit(main())
