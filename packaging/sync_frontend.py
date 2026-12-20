r"""Copy the built frontend bundle into the served static directory.

Usage (from the project root, after ``cd webui && pnpm build``):

    python packaging/sync_frontend.py

This used to live in ``build_exe.py`` (retired exe packaging); the copy
itself is distribution-independent — ``webapp/static`` must always match
``webui/dist`` before packaging or releasing.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
WEBUI_DIST = PROJECT / "webui" / "dist"
STATIC_DIR = PROJECT / "src" / "bpi_vif_manager" / "webapp" / "static"


def _force_utf8_stdio() -> None:
    """Same cp1252-vs-Chinese-paths guard as build_dist_package (see there)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError, ValueError):
            pass


def integrate_frontend() -> None:
    if not (WEBUI_DIST / "index.html").is_file():
        raise SystemExit(
            f"Frontend bundle missing: {WEBUI_DIST}\\index.html\n"
            "Build it first:  cd webui && pnpm build"
        )
    if STATIC_DIR.exists():
        shutil.rmtree(STATIC_DIR)
    shutil.copytree(WEBUI_DIST, STATIC_DIR)
    count = sum(1 for _ in STATIC_DIR.rglob("*") if _.is_file())
    print(f"frontend integrated: {count} files -> {STATIC_DIR}")


if __name__ == "__main__":
    _force_utf8_stdio()
    integrate_frontend()
