from bpi_vif_manager.gui.connection_bar import ConnectionBar


def test_set_host_updates_field(qapp):
    bar = ConnectionBar()
    bar.set_host("192.168.2.1")
    assert bar.get_host() == "192.168.2.1"


def test_retranslate_keeps_connected_status(qapp):
    """Language switch must not reset the status label while connected."""
    from bpi_vif_manager.gui.i18n import tr

    bar = ConnectionBar()
    bar.set_connected(True, "(2 radios)")
    bar.retranslate_ui()
    assert bar._status_label.text() == f"{tr('connected')} (2 radios)"


def test_retranslate_keeps_disconnected_status(qapp):
    from bpi_vif_manager.gui.i18n import tr

    bar = ConnectionBar()
    bar.set_connected(True, "(2 radios)")
    bar.set_connected(False)
    bar.retranslate_ui()
    assert bar._status_label.text() == tr("disconnected")
