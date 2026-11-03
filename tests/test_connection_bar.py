from bpi_vif_manager.gui.connection_bar import ConnectionBar


def test_set_host_updates_field(qapp):
    bar = ConnectionBar()
    bar.set_host("192.168.2.1")
    assert bar.get_host() == "192.168.2.1"
