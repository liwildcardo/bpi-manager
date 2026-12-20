r"""Copy the built frontend bundle into the served static directory.

Usage (from the project root, after ``cd webui && pnpm build``):

    python packaging/sync_frontend.py

This used to live in ``build_exe.py`` (retired exe packaging); the copy
itself is distribution-independent — ``webapp/static`` must always match
``webui/dist`` before packaging or releasing.
"""

from __future__ import annotations

import shutil
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
WEBUI_DIST = PROJECT / "webui" / "dist"
STATIC_DIR = PROJECT / "src" / "bpi_vif_manager" / "webapp" / "static"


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
    integrate_frontend()
