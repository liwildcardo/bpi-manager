from PySide6.QtCore import Qt

from bpi_vif_manager.gui.client_panel import _COL_STATUS, ClientPanel
from bpi_vif_manager.models import VifStatus


def _vs(index: int, ip: str = "", state: str = "disconnect") -> VifStatus:
    return VifStatus(
        index=index,
        radio_name="radio0",
        ssid="s",
        bssid="b",
        ip_address=ip,
        state=state,
        macaddr=f"02:00:00:00:00:0{index}",
        band="2g",
    )


def _set_checked(panel: ClientPanel, row: int, checked: bool = True) -> None:
    item = panel._table.item(row, 0)
    item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)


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


def test_delete_emits_checked_indices_only(qapp):
    panel = ClientPanel()
    got: list[list[int]] = []
    panel.vif_delete_requested.connect(got.append)
    panel.update_clients([_vs(0), _vs(1), _vs(2)])
    _set_checked(panel, 0)
    _set_checked(panel, 2)
    panel._delete_btn.click()
    assert got == [[0, 2]]


def test_delete_without_checks_emits_nothing(qapp):
    panel = ClientPanel()
    got: list[list[int]] = []
    panel.vif_delete_requested.connect(got.append)
    panel.update_clients([_vs(0), _vs(1)])
    panel._delete_btn.click()
    assert got == []


def test_check_state_survives_table_refresh(qapp):
    panel = ClientPanel()
    panel.update_clients([_vs(0), _vs(1)])
    _set_checked(panel, 1)
    panel.update_clients([_vs(0), _vs(1), _vs(2)])
    checked = [panel._table.item(row, 0).checkState() == Qt.CheckState.Checked for row in range(3)]
    assert checked == [False, True, False]


def test_checked_index_forgotten_when_row_disappears(qapp):
    panel = ClientPanel()
    panel.update_clients([_vs(0), _vs(1)])
    _set_checked(panel, 1)
    panel.update_clients([_vs(0)])  # index 1 gone
    panel.update_clients([_vs(0), _vs(1)])  # index 1 reappears
    assert panel._table.item(1, 0).checkState() == Qt.CheckState.Unchecked


def test_reconnect_emits_checked_indices_only(qapp):
    panel = ClientPanel()
    got: list[list[int]] = []
    panel.vif_reconnect_requested.connect(got.append)
    panel.update_clients([_vs(0), _vs(1), _vs(2)])
    _set_checked(panel, 1)
    panel._reconnect_btn.click()
    assert got == [[1]]


def test_reconnect_without_checks_emits_nothing(qapp):
    panel = ClientPanel()
    got: list[list[int]] = []
    panel.vif_reconnect_requested.connect(got.append)
    panel.update_clients([_vs(0), _vs(1)])
    panel._reconnect_btn.click()
    assert got == []


def test_status_column_follows_three_states(qapp):
    """在线 = 关联+IP；离线 = 关联无 IP；未关联 = 未关联（即使接口还挂着旧 IP）。

    State is the single source of truth: a stale IP with a dead wireless link
    must not render as online.
    """
    from bpi_vif_manager.gui.i18n import tr

    panel = ClientPanel()
    panel.update_clients(
        [
            _vs(0, ip="192.168.1.50", state="online"),
            _vs(1, state="offline"),
            _vs(2, state="disconnect"),
            _vs(3, ip="192.168.1.99", state="disconnect"),
        ]
    )
    labels = [panel._table.item(row, _COL_STATUS).text() for row in range(4)]
    assert labels == [
        tr("status_online"),
        tr("status_offline"),
        tr("status_disconnect"),
        tr("status_disconnect"),
    ]
    colors = [panel._table.item(row, _COL_STATUS).foreground().color().name() for row in range(4)]
    assert colors == ["#008000", "#ffa500", "#ff0000", "#ff0000"]
