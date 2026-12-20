"""apk install error parsing: surface missing dependencies, drop cache noise.

The real failure users hit when uploading an incomplete .apk set is buried
under a wall of `WARNING: opening from cache ...` lines, with the actionable
`<pkg> (no such package)` block at the very end.
"""

from __future__ import annotations

from bpi_vif_manager.webapp import ops
from bpi_vif_manager.webapp.ops import apk_error_summary

_REAL_STDERR = """\
WARNING: opening from cache https://mirrors.vsean.net/openwrt/releases/25.12.2/\
targets/mediatek/filogic/packages/packages.adb: No such file or directory
WARNING: opening from cache https://mirrors.vsean.net/openwrt/releases/25.12.2/\
packages/aarch64_cortex-a53/base/packages.adb: No such file or directory
ERROR: unable to select packages:
  libnghttp2-14 (no such package):
    required by: libcurl4-8.23.0-r1[libnghttp2-14]
"""


def test_missing_dependency_names_are_extracted():
    missing, _detail = apk_error_summary(_REAL_STDERR)
    assert missing == ["libnghttp2-14"]


def test_detail_keeps_the_error_block_and_drops_warnings():
    _missing, detail = apk_error_summary(_REAL_STDERR)
    assert "WARNING" not in detail
    assert detail.startswith("ERROR: unable to select packages:")
    assert "libnghttp2-14 (no such package)" in detail
    assert "required by: libcurl4" in detail


def test_multiple_missing_packages():
    stderr = (
        "ERROR: unable to select packages:\n"
        "  libcurl4 (no such package):\n"
        "    required by: curl-8.23.0-r1[libcurl4]\n"
        "  libnghttp2-14 (no such package):\n"
        "    required by: libcurl4-8.23.0-r1[libnghttp2-14]\n"
    )
    missing, _ = apk_error_summary(stderr)
    assert missing == ["libcurl4", "libnghttp2-14"]


def test_other_failure_keeps_non_warning_lines():
    stderr = "ERROR: remote repository does not exist\nmore detail\n"
    missing, detail = apk_error_summary(stderr)
    assert missing == []
    assert "WARNING" not in detail
    assert "remote repository does not exist" in detail
    assert "more detail" in detail


def test_empty_stderr_degrades_gracefully():
    missing, detail = apk_error_summary("")
    assert missing == []
    assert detail  # never an empty message


def test_run_install_packages_logs_missing_deps_and_clean_detail(monkeypatch, tmp_path):
    """The failure path must surface the missing package names, not the
    WARNING wall, so the log panel tells the user what to upload."""
    apk = tmp_path / "curl-8.23.0-r1.apk"
    apk.write_bytes(b"dummy")
    events: list[tuple[str, str, dict]] = []

    class _Upload:
        returncode = 0
        stderr = ""
        stdout = ""

    class _Install:
        returncode = 1
        stderr = _REAL_STDERR
        stdout = ""

    monkeypatch.setattr(ops, "upload_file", lambda *a, **k: _Upload())
    monkeypatch.setattr(ops, "ssh_exec", lambda *a, **k: _Install())

    def log(level, key, **params):
        events.append((level, key, params))

    assert ops.run_install_packages("192.168.1.1", "root", [apk], log) is False
    keys = [key for _, key, _ in events]
    assert "pkg_missing_deps" in keys
    assert "install_failed" in keys
    missing = next(p for _, key, p in events if key == "pkg_missing_deps")
    assert missing["packages"] == "libnghttp2-14"
    failed = next(p for _, key, p in events if key == "install_failed")
    assert "WARNING" not in failed["error"]
    assert failed["error"].startswith("ERROR: unable to select packages:")
