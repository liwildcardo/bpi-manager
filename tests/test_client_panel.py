from bpi_vif_manager.gui.client_panel import ClientPanel


def test_interval_spin_defaults_to_10s(qapp):
    panel = ClientPanel()
    assert panel._interval_spin.value() == 10


def test_interval_change_emits_signal(qapp):
    panel = ClientPanel()
    got: list[int] = []
    panel.interval_changed.connect(got.append)
    panel._interval_spin.setValue(30)
    assert got == [30]


def test_refresh_button_emits_signal(qapp):
    panel = ClientPanel()
    got: list[bool] = []
    panel.refresh_requested.connect(lambda: got.append(True))
    panel._refresh_clients_btn.click()
    assert got == [True]
