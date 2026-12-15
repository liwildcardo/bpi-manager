"""Data-quality gate for the preset download catalog (frontend data).

The user requirement: 100 download links, files as diverse across sites as
possible, durable, reasonable sizes. This pins the mechanical parts:
exactly 100 entries, 100 DISTINCT files (no same-file-on-7-mirrors padding),
sane sizes, and full traceability to the live probe results.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
PRESETS_TS = ROOT / "webui" / "src" / "data" / "downloadPresets.ts"
PROBE_JSON = ROOT / "probe-results-3.json"

ENTRY_RE = re.compile(r'^\s*(\{.*\}),\s*$', re.M)


def load_presets() -> list[dict]:
    text = PRESETS_TS.read_text(encoding="utf-8")
    return [json.loads(m) for m in ENTRY_RE.findall(text)]


def test_exactly_100_entries():
    assert len(load_presets()) == 100


def test_all_entries_are_distinct_files():
    """No padding with the same file mirrored on N sites (user: 100个文件)."""
    presets = load_presets()
    basenames = [
        unquote(urlparse(p["url"]).path).rsplit("/", 1)[-1].lower() for p in presets
    ]
    dupes = {b for b in basenames if basenames.count(b) > 1}
    assert not dupes, f"duplicate files in catalog: {sorted(dupes)}"


def test_sizes_are_reasonable():
    for p in load_presets():
        assert 1_000_000 <= p["bytes"] <= 4_000_000_000, p


def test_site_diversity_floor():
    assert len({p["site"] for p in load_presets()}) >= 55


def test_every_entry_traces_to_a_live_probe():
    probes = {r["url"]: r for r in json.loads(PROBE_JSON.read_text(encoding="utf-8"))}
    for p in load_presets():
        rec = probes.get(p["url"])
        assert rec is not None, f"not probed: {p['url']}"
        assert rec["status"] in (200, 206), p["url"]
        assert rec["size"] == p["bytes"], p["url"]
