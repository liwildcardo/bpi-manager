"""Shared test isolation fixtures.

Application data now lives beside the tool (``<tool folder>/data`` and
``<tool folder>/logs``). Tests must never read or write the real files that
sit next to the repo, so the tool folder is redirected to a per-test temp
directory by default; everything (device inventory, monitor DB, config,
exports, logs) resolves under it. Tests that need a specific path can still
monkeypatch ``localfs.tool_folder`` themselves.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_tool_folder(monkeypatch, tmp_path):
    from bpi_vif_manager.webapp import localfs

    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
