"""i18n table completeness and formatting tests for the web backend."""

from __future__ import annotations

from bpi_vif_manager.webapp import i18n


def test_every_key_has_en_and_zh():
    missing = []
    for key, entry in i18n.TRANSLATIONS.items():
        if "en" not in entry or not entry["en"]:
            missing.append((key, "en"))
        if "zh" not in entry or not entry["zh"]:
            missing.append((key, "zh"))
    assert missing == []


def test_all_desktop_keys_are_covered():
    """The web table must be a superset of gui/i18n.py (parity contract)."""
    from bpi_vif_manager.gui import i18n as gui_i18n  # requires PySide6 (dev only)

    missing = set(gui_i18n._TRANSLATIONS) - set(i18n.TRANSLATIONS)  # noqa: SLF001
    assert missing == set()


def test_tr_formats_placeholders():
    assert i18n.tr("connecting_to", "en", host="1.2.3.4") == "Connecting to 1.2.3.4..."
    assert i18n.tr("connecting_to", "zh", host="1.2.3.4") == "正在连接 1.2.3.4..."


def test_tr_unknown_key_returns_key():
    assert i18n.tr("no_such_key", "en") == "no_such_key"


def test_tr_bad_params_degrades_to_template():
    text = i18n.tr("connecting_to", "en")  # missing host
    assert text == "Connecting to {host}..."


def test_language_persistence_roundtrip(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    monkeypatch.setattr(i18n, "config_path", lambda: cfg)
    assert i18n.load_language() == "en"
    i18n.save_language("zh")
    assert i18n.load_language() == "zh"
    i18n.save_language("bogus")  # ignored
    assert i18n.load_language() == "zh"
