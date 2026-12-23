"""Local filesystem helpers for the web tool: tool folder, save-dir resolution,
directory browsing for the capture save-path picker.

All paths are on the PC running the exe (desktop-parity semantics).
"""

from __future__ import annotations

import os
import re
import string
import sys
import webbrowser
from pathlib import Path
from typing import Any

DEFAULT_SAVE_DIR_NAME = "captures"
APP_DATA_DIR_NAME = "data"
APP_LOGS_DIR_NAME = "logs"


def tool_folder() -> Path:
    """Folder containing the tool: exe dir when frozen, project root in source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def data_dir() -> Path:
    """Persistent app data directory beside the tool: ``<tool folder>/data``.

    Device inventory, monitor database, config and exported CSV logs all live
    here — never in the user's home / system directory. Created on demand.
    """
    path = tool_folder() / APP_DATA_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    """Runtime log directory beside the tool: ``<tool folder>/logs``."""
    path = tool_folder() / APP_LOGS_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_save_dir(raw: str) -> Path:
    """Resolve a user-entered save dir: empty -> <tool>/captures, relative ->
    <tool>/<input>, absolute -> as-is. Expands ``~`` to the user home."""
    text = os.path.expanduser((raw or "").strip())
    p = Path(text) if text else Path(DEFAULT_SAVE_DIR_NAME)
    return p if p.is_absolute() else tool_folder() / p


def list_roots() -> list[str]:
    """Top-level browse roots: drive letters on Windows, "/" elsewhere."""
    if os.name == "nt":
        return [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").is_dir()]
    return ["/"]


def list_dirs(path: str) -> dict[str, Any]:
    """List subdirectory names (sorted) of ``path``.

    Returns {"path": str, "parent": str | None, "dirs": list[str]};
    ``parent`` is None at a filesystem root. Raises FileNotFoundError for a
    missing path, NotADirectoryError for a file.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"No such directory: {p}")
    if not p.is_dir():
        raise NotADirectoryError(f"Not a directory: {p}")
    dirs = sorted(e.name for e in p.iterdir() if e.is_dir())
    parent = None if p.parent == p else str(p.parent)
    return {"path": str(p), "parent": parent, "dirs": dirs}


def open_local_report(path: Path) -> bool:
    """Open one generated HTML report in the local default browser."""
    candidate = Path(path)
    if not candidate.is_absolute():
        raise ValueError("report path must be absolute")
    resolved = candidate.resolve()
    export_root = (data_dir() / "exports").resolve()
    valid_name = bool(re.fullmatch(r"fleet-monitor-report-[A-Za-z0-9._-]+\.html", resolved.name))
    if resolved.parent != export_root or not valid_name or not resolved.is_file():
        raise ValueError("invalid report path")
    if os.name == "nt":
        os.startfile(str(resolved))
        return True
    return bool(webbrowser.open(resolved.as_uri(), new=2))
