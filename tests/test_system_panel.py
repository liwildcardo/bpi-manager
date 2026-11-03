from bpi_vif_manager.gui.system_panel import SystemPanel


def test_lan_group_initially_disabled(qapp):
    panel = SystemPanel()
    assert not panel._lan_input.isEnabled()
    assert not panel._lan_apply_btn.isEnabled()


def test_set_lan_ip_enabled_toggles_controls(qapp):
    panel = SystemPanel()
    panel.set_lan_ip_enabled(True)
    assert panel._lan_input.isEnabled() and panel._lan_apply_btn.isEnabled()
    panel.set_lan_ip_enabled(False)
    assert not panel._lan_input.isEnabled()


def test_update_lan_ip_shows_value(qapp):
    panel = SystemPanel()
    panel.update_lan_ip("192.168.2.1")
    assert "192.168.2.1" in panel._lan_current_label.text()


def test_apply_click_emits_raw_input(qapp):
    panel = SystemPanel()
    got: list[str] = []
    panel.lan_ip_apply_requested.connect(got.append)
    panel.set_lan_ip_enabled(True)  # button is disabled until connected
    panel._lan_input.setText("10.0.0.1")
    panel._lan_apply_btn.click()
    assert got == ["10.0.0.1"]
