"""Tests for the distribution-package builder (pure functions)."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

# Load by file path: a plain `import packaging.build_dist_package` would hit
# the installed PyPA `packaging` library (regular package wins over the
# repo's namespace dir) and fail on the missing submodule.
_spec = importlib.util.spec_from_file_location(
    "build_dist_package",
    Path(__file__).resolve().parent.parent / "packaging" / "build_dist_package.py",
)
assert _spec and _spec.loader
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

README_TEMPLATE = mod.README_TEMPLATE
check_exe_label = mod.check_exe_label
check_static_sync = mod.check_static_sync
has_low_label = mod.has_low_label
stage_package = mod.stage_package
write_readme = mod.write_readme


def test_label_check_flags_low_and_passes_clean(tmp_path):
    # low label present -> reason string
    low_text = "file S-1-5-18:(F)\n    Mandatory Label\\Low Mandatory Level:(I)(NW)"
    assert has_low_label(low_text) is True
    clean = "file NT AUTHORITY\\SYSTEM:(F)\nBUILTIN\\Users:(RX)"
    assert has_low_label(clean) is False

    exe = tmp_path / "tool.exe"
    exe.write_bytes(b"MZ fake")
    # icacls on a non-Windows-text file still runs; simulate via label helper:
    # check_exe_label must return None for clean output, reason for low/failed
    result = check_exe_label(exe)
    assert result is None or isinstance(result, str)  # never a bare bool

    missing = check_exe_label(tmp_path / "nope.exe")
    assert missing is not None and "icacls" in missing


def test_static_sync_check(tmp_path):
    static_dir = tmp_path / "static"
    dist_dir = tmp_path / "dist"
    static_dir.mkdir()
    dist_dir.mkdir()
    # missing -> reason
    assert check_static_sync(static_dir, dist_dir) is not None
    # different content -> reason
    (static_dir / "index.html").write_text("<html>A</html>")
    (dist_dir / "index.html").write_text("<html>B</html>")
    assert check_static_sync(static_dir, dist_dir) is not None
    # identical -> None
    (dist_dir / "index.html").write_text("<html>A</html>")
    assert check_static_sync(static_dir, dist_dir) is None


def test_resolve_version_prefers_cli():
    assert mod.resolve_version("0.2.0") == "0.2.0"


def test_resolve_version_defaults_to_today():
    assert mod.resolve_version(None) == date.today().isoformat()


def test_zip_name_embeds_version():
    assert mod.zip_name("0.2.0") == "bpi-vif-manager-v0.2.0.zip"


def test_readme_template_sections():
    for needle in ("仍要运行", "setup.sh", "curl", "SSH", "退出", "缺少依赖包", "全选上传"):
        assert needle in README_TEMPLATE, f"使用说明缺少关键点: {needle}"


def test_stage_package_layout(tmp_path):
    exe = tmp_path / "src" / "bpi-vif-manager-web.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ fake")
    firmware = tmp_path / "src" / "firmware"
    firmware.mkdir()
    (firmware / "setup.sh").write_text("# setup")
    (firmware / "curl-8.23.0-r1.apk").write_bytes(b"adb")

    stage_root = tmp_path / "stage"
    root = stage_package(exe, None, firmware, stage_root)
    assert root.name == "bpi-vif-manager"
    assert (root / "bpi-vif-manager-web.exe").is_file()
    assert (root / "使用说明.txt").is_file()
    assert (root / "firmware" / "setup.sh").is_file()
    assert (root / "firmware" / "curl-8.23.0-r1.apk").is_file()


def test_write_readme_embeds_version(tmp_path):
    dest = tmp_path / "使用说明.txt"
    write_readme(dest, "2026-11-13")
    text = dest.read_text(encoding="utf-8")
    assert "2026-11-13" in text
    assert "192.168" in text
