"""Tests for webapp.localfs: tool folder, save-dir resolution, directory listing."""

from __future__ import annotations

from pathlib import Path

import pytest

from bpi_vif_manager.webapp import localfs


def test_resolve_save_dir_empty_uses_default_under_tool_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("") == tmp_path / "captures"


def test_resolve_save_dir_relative_joins_tool_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("pcap1") == tmp_path / "pcap1"


def test_resolve_save_dir_absolute_untouched(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    target = tmp_path / "abs"
    assert localfs.resolve_save_dir(str(target)) == target


def test_resolve_save_dir_expands_home(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("~/caps") == Path.home() / "caps"


def test_resolve_save_dir_strips_whitespace_and_trailing_sep(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("  pcap1/  ") == tmp_path / "pcap1"


def test_list_dirs_returns_sorted_dir_names_only(tmp_path):
    (tmp_path / "b_dir").mkdir()
    (tmp_path / "a_dir").mkdir()
    (tmp_path / "f.txt").write_text("x")
    out = localfs.list_dirs(str(tmp_path))
    assert out["dirs"] == ["a_dir", "b_dir"]
    assert out["path"] == str(tmp_path)
    assert out["parent"] == str(tmp_path.parent)


def test_list_dirs_root_parent_is_none(tmp_path):
    anchor = tmp_path.anchor  # "C:\\" on Windows, "/" on POSIX
    assert localfs.list_dirs(anchor)["parent"] is None


def test_list_dirs_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        localfs.list_dirs(str(tmp_path / "nope"))


def test_list_dirs_file_path_raises(tmp_path):
    f = tmp_path / "f.txt"
    f.write_text("x")
    with pytest.raises(NotADirectoryError):
        localfs.list_dirs(str(f))


def test_list_roots_lists_existing_roots():
    roots = localfs.list_roots()
    assert roots
    assert all(Path(r).is_dir() for r in roots)
