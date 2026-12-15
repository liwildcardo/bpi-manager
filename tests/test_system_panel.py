from PySide6.QtWidgets import QScrollArea

from bpi_vif_manager.gui.system_panel import SystemPanel


def test_update_fan_status_does_not_write_back(qapp):
    """Reading device state must not trigger fan_mode_changed (no write-back)."""
    panel = SystemPanel()
    got: list[str] = []
    panel.fan_mode_changed.connect(got.append)
    panel.update_fan_status({"enable": 2, "pwm": 255})
    assert panel._fan_off.isChecked()
    assert got == []


def test_update_fan_status_maps_inverted_pwm_polarity(qapp):
    """pwm=0 is full speed ('on'); pwm=255 is stopped ('off') on this board."""
    panel = SystemPanel()
    panel.update_fan_status({"enable": 2, "pwm": 0})
    assert panel._fan_on.isChecked()
    panel.update_fan_status({"enable": 2, "pwm": 255})
    assert panel._fan_off.isChecked()
    panel.update_fan_status({"enable": 1, "pwm": 128})
    assert panel._fan_auto.isChecked()


def test_fan_radio_click_still_emits_mode(qapp):
    panel = SystemPanel()
    got: list[str] = []
    panel.fan_mode_changed.connect(got.append)
    panel._fan_on.setChecked(True)
    assert got == ["on"]


def test_set_fan_mode_selected_updates_radio_silently(qapp):
    panel = SystemPanel()
    got: list[str] = []
    panel.fan_mode_changed.connect(got.append)
    panel.set_fan_mode_selected("auto")
    assert panel._fan_auto.isChecked()
    assert got == []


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


def test_pkg_group_initially_disabled(qapp):
    panel = SystemPanel()
    assert not panel._pkg_install_btn.isEnabled()
    assert panel._pkg_path_input.text().endswith("firmware")


def test_pkg_install_emits_selected_path(qapp):
    panel = SystemPanel()
    got: list[str] = []
    panel.install_requested.connect(got.append)
    panel.set_install_enabled(True)
    panel._pkg_path_input.setText("/tmp/apks")
    panel._pkg_install_btn.click()
    assert got == ["/tmp/apks"]


def test_pkg_browse_updates_path(qapp, monkeypatch):
    monkeypatch.setattr(
        "bpi_vif_manager.gui.system_panel.QFileDialog.getExistingDirectory",
        lambda *a, **k: "D:/picked",
    )
    panel = SystemPanel()
    panel._pkg_browse_btn.click()
    assert panel._pkg_path_input.text() == "D:/picked"


def test_system_panel_has_scroll_area(qapp):
    panel = SystemPanel()
    scroll = panel.findChild(QScrollArea)
    assert scroll is not None
    assert scroll.widgetResizable()
    assert scroll.widget() is not None


def test_scroll_content_keeps_natural_height(qapp):
    panel = SystemPanel()
    scroll = panel.findChild(QScrollArea)
    panel.resize(800, 150)  # squeeze the viewport
    panel.layout().activate()
    # Content keeps its natural (tall) size hint -> groups are not compressed
    assert scroll.widget().sizeHint().height() > 200
