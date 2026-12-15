r"""Build the double-click exe: integrate the frontend bundle, run PyInstaller.

Usage (from the project root):
    .build-venv\\Scripts\\python.exe packaging\\build_exe.py [--out DIR]

Steps:
1. copy webui/dist -> src/bpi_vif_manager/webapp/static (frontend must be
   built first: ``pnpm build`` in webui/)
2. run PyInstaller on packaging/bpi-web.spec (one-file, windowed)
3. the result is dist/bpi-vif-manager-web.exe
4. with ``--out DIR`` the exe is also copied to DIR

IMPORTANT - mandatory integrity label: if the project tree carries an
inherited ``Mandatory Label\Low Mandatory Level`` (e.g. left behind by a
sandbox), every exe built inside it runs at LOW integrity and cannot open
the user's browser (Edge shows "现有实例正在以提升的权限运行") or write the
home log file. The label cannot be stripped from inside the tree, so the
shipped exe must live OUTSIDE it: pass ``--out`` to a normal folder such as
the Desktop, and use that copy. The script checks the label and warns.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
WEBUI_DIST = PROJECT / "webui" / "dist"
STATIC_DIR = PROJECT / "src" / "bpi_vif_manager" / "webapp" / "static"
SPEC = PROJECT / "packaging" / "bpi-web.spec"
EXE_NAME = "bpi-vif-manager-web.exe"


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
    print(f"[1/3] frontend integrated: {count} files -> {STATIC_DIR}")


def run_pyinstaller() -> Path:
    print("[2/3] running PyInstaller (this takes a minute)...")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC)]
    result = subprocess.run(cmd, cwd=PROJECT)
    if result.returncode != 0:
        raise SystemExit(f"PyInstaller failed with exit code {result.returncode}")
    exe = PROJECT / "dist" / EXE_NAME
    if not exe.is_file():
        raise SystemExit(f"PyInstaller finished but {exe} is missing")
    print(f"built: {exe} ({exe.stat().st_size / 1024 / 1024:.1f} MB)")
    return exe


def has_low_label(path: Path) -> bool:
    try:
        out = subprocess.run(
            ["icacls", str(path)], capture_output=True, text=True
        ).stdout
    except OSError:
        return False
    return "Mandatory Label\\Low Mandatory Level" in out


def deliver(exe: Path, out_dir: str | None) -> None:
    print("[3/3] checking mandatory integrity label...")
    low = has_low_label(exe)
    if not low:
        print(f"OK: {exe} has no low label - safe to double-click from dist.")
        return
    if out_dir:
        dest_dir = Path(out_dir).expanduser()
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / EXE_NAME
        shutil.copy2(exe, dest)
        if has_low_label(dest):
            raise SystemExit(
                f"{dest} still carries a low label - choose a different --out "
                "directory outside the project tree."
            )
        print(f"OK: clean copy delivered -> {dest}")
        print(f"NOTE: {exe} keeps the low label; double-click the copy above instead.")
    else:
        print(
            "WARNING: this exe inherited a LOW mandatory integrity label from the\n"
            "project tree. Run at low integrity it cannot open your browser\n"
            '(Edge shows "现有实例正在以提升的权限运行") and cannot write the home log.\n'
            "Deliver it OUTSIDE the project tree instead:\n"
            '  .build-venv\\Scripts\\python packaging\\build_exe.py --out "%USERPROFILE%\\Desktop"'
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the web-tool exe")
    parser.add_argument(
        "--out",
        default=None,
        help="also copy the exe to this directory (use a folder outside the "
        "project tree, e.g. the Desktop, when the tree carries a low label)",
    )
    parser.add_argument(
        "--skip-integrate",
        action="store_true",
        help="skip the webui/dist -> webapp/static copy (for environments "
        "where that copy must be done externally, e.g. per-file sandbox rules)",
    )
    args = parser.parse_args()
    if not args.skip_integrate:
        integrate_frontend()
    exe = run_pyinstaller()
    deliver(exe, args.out)


if __name__ == "__main__":
    main()
