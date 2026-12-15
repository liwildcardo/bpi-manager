"""Tests for the portable double-click launcher (generator + script)."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

# Load by file path: repo's packaging/ dir name collides with the installed
# PyPA `packaging` library (same ruling as test_dist_package.py).
_spec = importlib.util.spec_from_file_location(
    "build_portable_runtime",
    Path(__file__).resolve().parent.parent / "packaging" / "build_portable_runtime.py",
)
assert _spec and _spec.loader
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

ROOT = Path(__file__).resolve().parent.parent


def test_requirements_covers_exactly_runtime_deps():
    text = (ROOT / "requirements-runtime.txt").read_text(encoding="utf-8")
    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    names = {
        ln.split("==")[0].split(">=")[0].split("[")[0].strip().lower() for ln in lines
    }
    assert names == {"fastapi", "uvicorn", "python-multipart"}, lines
    assert not any("httpx" in ln or "pyside" in ln.lower() for ln in lines)


def test_embeddable_candidates_have_primary_and_mirror():
    urls = gen.embeddable_candidates()
    assert len(urls) == 2
    assert all(u.endswith("python-3.12.10-embed-amd64.zip") for u in urls)
    assert "python.org" in urls[0]
    assert "npmmirror" in urls[1]


def test_build_pip_download_cmd_pins_mirror_and_platform():
    cmd = gen.build_pip_download_cmd(Path("req.txt"), Path("wheels"))
    assert "https://mirrors.aliyun.com/pypi/simple" in cmd
    assert "--only-binary=:all:" in cmd
    assert cmd[cmd.index("--platform") + 1] == "win_amd64"
    assert cmd[cmd.index("--python-version") + 1] == "3.12"
    assert "-r" in cmd and "req.txt" in cmd
    assert cmd[-1] == "wheels" or str(Path("wheels")) in cmd


def test_fix_pth_idempotent_and_contains_paths(tmp_path):
    python_dir = tmp_path / "python"
    python_dir.mkdir()
    pth = python_dir / "python312._pth"
    pth.write_text("python312.zip\n.\n#import site\n", encoding="utf-8")

    gen.fix_pth(python_dir)
    first = pth.read_text(encoding="utf-8")
    assert "Lib\\site-packages" in first
    assert "..\\..\\src" in first
    assert first.count("Lib\\site-packages") == 1

    gen.fix_pth(python_dir)  # second run must not duplicate lines
    assert pth.read_text(encoding="utf-8") == first


def test_install_wheels_extracts_into_site_packages(tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    site = tmp_path / "site-packages"
    site.mkdir()
    wheel = wheels / "foo-1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as zf:
        zf.writestr("foo/__init__.py", "__version__ = '1.0'\n")
        zf.writestr("foo-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: foo\n")

    count = gen.install_wheels(wheels, site)
    assert count >= 1
    assert (site / "foo" / "__init__.py").is_file()
    assert (site / "foo-1.0.dist-info" / "METADATA").is_file()


def test_launch_bat_checks_runtime_and_pauses():
    raw = (ROOT / "启动.bat").read_bytes()
    # cmd parses batch files with the OEM/ANSI codepage: a UTF-8 file plus
    # `chcp 65001` desyncs cmd's byte offsets (observed live: cmd executed
    # 'f'/'ho'/'/b' fragments as commands). GBK (CP936) is the proven
    # encoding for Chinese batch files on zh-CN Windows; no chcp allowed.
    assert not raw.startswith(b"\xef\xbb\xbf"), "启动.bat must be GBK without BOM"
    # cmd requires CRLF: an LF-only batch file fails with
    # "The syntax of the command is incorrect" before any line runs.
    assert b"\r\n" in raw, "启动.bat must use CRLF line endings"
    assert b"\n" not in raw.replace(b"\r\n", b""), "no bare LF allowed in a .bat"
    bat = raw.decode("gbk")  # must be valid GBK...
    assert "缺少 runtime" in bat, "...and the Chinese error must survive GBK decoding"
    assert "chcp" not in bat
    assert 'cd /d "%~dp0"' in bat
    assert "runtime\\python\\python.exe" in bat
    assert "-m bpi_vif_manager.webapp.launcher" in bat
    assert "%*" in bat  # arg passthrough (e.g. --no-browser for smoke runs)
    assert bat.count("pause") >= 2  # error branch AND normal exit both hold the window
