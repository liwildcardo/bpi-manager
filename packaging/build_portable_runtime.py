r"""Build ``runtime/``: embeddable Python with runtime deps pre-installed.

Recipient flow: double-click ``start.bat`` ->
``runtime\python\python.exe -m bpi_vif_manager.webapp.launcher`` — no
network, no installer, no admin rights, no pip at runtime.

Design: docs/superpowers/specs/2026-11-17-portable-launcher-design.md

Flow:
  1. download python-3.12.x-embed-amd64.zip (python.org, npmmirror fallback)
  2. extract to runtime/python/ and rewrite python*._pth so it contains
     ``Lib\\site-packages`` and ``..\\..\\src`` (an existing _pth file
     shadows PYTHONPATH, so the source tree must be listed there)
  3. pip download the runtime requirements from the Aliyun mirror
     (--only-binary / --platform win_amd64: this machine has no direct
     PyPI access and win-only extras like uvloop must not be pulled)
  4. extract every wheel into runtime/python/Lib/site-packages/ (a wheel
     is a zip; we only ever run ``python -m``, so no console scripts and
     no pip are needed at runtime)
  5. import smoke test; non-zero exit on any failure

Run: ``.build-venv\\Scripts\\python.exe packaging\\build_portable_runtime.py``
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
PYTHON_VERSION = "3.12.10"
EMBEDDABLE_NAME = f"python-{PYTHON_VERSION}-embed-amd64.zip"
CANDIDATES = [
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{EMBEDDABLE_NAME}",
    f"https://registry.npmmirror.com/-/binary/python/{PYTHON_VERSION}/{EMBEDDABLE_NAME}",
]
PYPI_INDEX = "https://mirrors.aliyun.com/pypi/simple"
RUNTIME = PROJECT / "runtime"
PYTHON_DIR = RUNTIME / "python"
REQUIREMENTS = PROJECT / "requirements-runtime.txt"
SMOKE = "import fastapi, uvicorn, multipart; import bpi_vif_manager.webapp.app"


def _force_utf8_stdio() -> None:
    """Same cp1252-vs-Chinese-paths guard as build_dist_package (see there)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError, ValueError):
            pass


def embeddable_candidates() -> list[str]:
    """Primary source first, mirror fallback."""
    return list(CANDIDATES)


def build_pip_download_cmd(req_file: Path, dest: Path) -> list[str]:
    return [
        sys.executable,
        "-m",
        "pip",
        "download",
        "-r",
        str(req_file),
        "-d",
        str(dest),
        "-i",
        PYPI_INDEX,
        "--only-binary=:all:",
        "--platform",
        "win_amd64",
        "--python-version",
        "3.12",
        "--no-cache-dir",
    ]


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)


def fetch_embeddable(tmp: Path) -> Path:
    last_err: object = "not attempted"
    for url in embeddable_candidates():
        dest = tmp / EMBEDDABLE_NAME
        try:
            print(f"  downloading {url}")
            download(url, dest)
            if dest.stat().st_size > 1_000_000:
                return dest
            last_err = f"suspiciously small ({dest.stat().st_size} bytes)"
        except OSError as e:
            last_err = e
    raise RuntimeError(f"embeddable python download failed: {last_err}")


def fix_pth(python_dir: Path) -> None:
    """Ensure python*._pth lists site-packages and the repo src (idempotent)."""
    pths = sorted(python_dir.glob("python*._pth"))
    if not pths:
        raise FileNotFoundError(f"no python*._pth in {python_dir}")
    pth = pths[0]
    lines = [ln.strip() for ln in pth.read_text(encoding="utf-8").splitlines() if ln.strip()]
    for needed in ("Lib\\site-packages", "..\\..\\src"):
        if needed not in lines:
            lines.append(needed)
    pth.write_text("\n".join(lines) + "\n", encoding="utf-8")


def install_wheels(wheels_dir: Path, site_packages: Path) -> int:
    """Extract every wheel (a zip) into site-packages. Returns file count."""
    total = 0
    for whl in sorted(wheels_dir.glob("*.whl")):
        with zipfile.ZipFile(whl) as zf:
            zf.extractall(site_packages)
            total += len(zf.namelist())
    return total


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    if not REQUIREMENTS.is_file():
        print(f"[FAIL] missing {REQUIREMENTS}")
        return 1
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    PYTHON_DIR.mkdir(parents=True)

    with tempfile.TemporaryDirectory(prefix="bpi-runtime-") as tmp_s:
        tmp = Path(tmp_s)

        print("[1/5] fetch embeddable python")
        zip_path = fetch_embeddable(tmp)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(PYTHON_DIR)
        print(f"      -> {PYTHON_DIR}")

        print("[2/5] fix python*._pth")
        fix_pth(PYTHON_DIR)

        print("[3/5] download wheels (aliyun mirror)")
        wheels = tmp / "wheels"
        wheels.mkdir()
        cmd = build_pip_download_cmd(REQUIREMENTS, wheels)
        proc = subprocess.run(cmd, cwd=PROJECT)
        if proc.returncode != 0:
            print("[FAIL] pip download failed")
            return 1

        print("[4/5] install wheels into site-packages")
        site = PYTHON_DIR / "Lib" / "site-packages"
        site.mkdir(parents=True, exist_ok=True)
        count = install_wheels(wheels, site)
        print(f"      extracted {count} files")

        print("[5/5] import smoke test")
        smoke = subprocess.run(
            [str(PYTHON_DIR / "python.exe"), "-c", SMOKE],
            cwd=PROJECT,
            capture_output=True,
            text=True,
        )
        if smoke.returncode != 0:
            print(smoke.stdout)
            print(smoke.stderr)
            print("[FAIL] smoke test failed")
            return 1
        print("      smoke OK")

    size = sum(f.stat().st_size for f in RUNTIME.rglob("*") if f.is_file())
    print(f"[OK] runtime ready: {RUNTIME} ({size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
