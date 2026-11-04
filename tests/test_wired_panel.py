"""Tests for the virtual wired clients panel."""

from bpi_vif_manager.gui.wired_panel import WiredPanel


def test_wired_panel_signals_and_defaults(qapp):
    panel = WiredPanel()
    assert panel._interval_spin.value() == 10
    got = []
    panel.create_requested.connect(lambda c, v: got.append(("create", c, v)))
    panel.delete_requested.connect(lambda i: got.append(("del", i)))
    panel.delete_all_requested.connect(lambda: got.append(("del_all",)))
    panel.refresh_requested.connect(lambda: got.append(("refresh",)))
    panel._count_spin.setValue(5)
    panel._vlan_input.setText("100")
    panel.set_enabled(True)  # Qt click() is a no-op on disabled buttons
    panel._create_btn.click()
    panel._refresh_btn.click()
    panel._delete_all_btn.click()
    assert ("create", 5, "100") in got and ("refresh",) in got and ("del_all",) in got


def test_wired_panel_update_clients_renders(qapp):
    from bpi_vif_manager.models import WiredClientStatus

    panel = WiredPanel()
    panel.update_clients(
        [
            WiredClientStatus(0, "02:aa", None, "192.168.1.8", "online"),
            WiredClientStatus(1, "02:bb", 100, "", "disconnect"),
        ]
    )
    assert panel._table.rowCount() == 2
    assert panel._table.item(0, 2).text() == "192.168.1.8"
    assert panel._table.item(1, 1).text() == "100"


def test_wired_panel_disabled_until_connected(qapp):
    panel = WiredPanel()
    assert not panel._create_btn.isEnabled()
    panel.set_enabled(True)
    assert panel._create_btn.isEnabled()


def test_vlan_placeholder_is_localized(qapp):
    from bpi_vif_manager.gui import i18n
    from bpi_vif_manager.gui.i18n import tr

    panel = WiredPanel()
    assert panel._vlan_input.placeholderText() == tr("wired_vlan_placeholder")
    panel.retranslate_ui()
    assert panel._vlan_input.placeholderText() == tr("wired_vlan_placeholder")
    entry = i18n._TRANSLATIONS["wired_vlan_placeholder"]
    assert entry["en"] == "1-4094 or leave empty"
    assert entry["zh"] == "1-4094 或留空"
