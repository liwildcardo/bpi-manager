"""Discover a running instance of this tool and sweep stale ``_MEI*`` dirs.

PyInstaller onefile extracts the runtime into a uniquely named ``_MEI*``
folder beside the exe (``runtime_tmpdir="."``) and removes it only when the
application exits. A second launch reuses the running instance instead of
starting a new one, and every frozen start best-effort deletes leftover
``_MEI*`` folders whose owner process is gone (a live instance keeps its
files locked, so a failed delete simply means "still running").
"""

from __future__ import annotations

import json
import os
import shutil
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from typing import Final

APP_ID: Final[str] = "bpi-vif-manager-web"
INSTANCE_PORT_RANGE: Final = range(8765, 8785)


def probe_instance(host: str, port: int, timeout: float = 0.4) -> bool:
    """True when a live instance of this tool answers on ``host:port``."""
    url = f"http://{host}:{port}/api/ping"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError):
        return False
    data = payload.get("data") if isinstance(payload, dict) else None
    return (
        isinstance(data, dict)
        and data.get("app") == APP_ID
        and not data.get("stopping")  # a dying instance is not reusable
    )


def find_running_instance(host: str, ports: Iterable[int] = INSTANCE_PORT_RANGE) -> str | None:
    """Base URL (``http://host:port``) of the first live instance, else None."""
    for port in ports:
        if probe_instance(host, port):
            return f"http://{host}:{port}"
    return None


def _dir_in_use(path: Path) -> bool:
    """True when any file inside resists write-open (held by a live process).

    A loaded DLL/pyd denies write-open on Windows, and a read-only file
    denies it anywhere. Deletion would fail midway and leave the directory
    partially gutted, so such directories must never be touched at all.
    """
    for file in path.rglob("*"):
        if not file.is_file():
            continue
        try:
            fd = os.open(file, os.O_RDWR)
        except OSError:
            return True
        os.close(fd)
    return False


def sweep_stale_mei_dirs(directory: Path) -> list[str]:
    """Best-effort delete stale ``_MEI*`` dirs in ``directory``.

    Returns the names of the directories actually removed. Directories whose
    files resist write-open belong to a live instance (possibly this one) and
    are skipped before any deletion is attempted; a failed delete (OSError)
    also leaves the folder alone.
    """
    removed: list[str] = []
    for path in sorted(directory.glob("_MEI*")):
        if not path.is_dir() or _dir_in_use(path):
            continue
        try:
            shutil.rmtree(path)
        except OSError:
            continue
        removed.append(path.name)
    return removed
