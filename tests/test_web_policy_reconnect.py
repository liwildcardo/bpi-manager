"""Whole-branch review regressions for connection ownership and applied UCI."""

from __future__ import annotations

import threading
from types import SimpleNamespace

from bpi_vif_manager.ubus_client import UbusError
from bpi_vif_manager.webapp import session as session_mod
from bpi_vif_manager.wireless_manager import WirelessManager
from tests.test_web_session import (
    FakeWiredManager,
    LeaseUbus,
    make_lease_policy_session,
    wait_job,
)

# Imported test fixtures must also register their cleanup in this module.
from tests.test_web_session import (  # noqa: F401 - register imported autouse fixture
    _stop_simulations_after_test as stop_simulations_after_test,
)


class PendingUbus(LeaseUbus):
    """Expose staged and committed UCI separately, as rpcd does."""

    def __init__(self) -> None:
        super().__init__()
        self.committed = {}
        self.fail_commit = False

    def uci_commit(self, config):
        if self.fail_commit:
            self.fail_commit = False
            raise UbusError(10, "temporary policy commit failure")
        result = super().uci_commit(config)
        self.committed = {name: dict(section) for name, section in self.network.items()}
        return result


def test_force_checkpoint_commits_without_staging_changes():
    client = PendingUbus()
    manager = WirelessManager(client)
    assert manager.ensure_policy_routes() is True
    assert manager.ensure_policy_routes() is False
    assert client.reloads == 1
    assert manager.ensure_policy_routes(force_commit=True) is True
    assert client.reloads == 2


def test_reconnect_applies_pending_lease_config_after_failed_commit(monkeypatch):
    monkeypatch.setattr("tests.test_web_session.LeaseUbus", PendingUbus)
    session, client, manager = make_lease_policy_session(monkeypatch)
    client.set_lease("192.168.88.12", "192.168.88.1")
    client.fail_commit = True
    session.poll_vif_statuses([0])
    assert client.network["vif0_rule"]["src"] == "192.168.88.12/32"  # Staged, not committed.
    assert client.committed["vif0_rule"]["src"] == "192.168.88.10/32"

    session.disconnect()
    reconnected = WirelessManager(client)
    reconnected._cached_max_stas = 19
    reconnected.has_fan_hardware = lambda: False
    session._on_connected(reconnected, [], "h", "root", "pw")
    session._stop_polling()

    assert client.committed["vif0_rule"]["src"] == "192.168.88.12/32"
    assert client.reloads == 1


def test_new_connect_recovers_while_previous_connect_blocks_after_successful_repair(monkeypatch):
    session, client, manager = make_lease_policy_session(monkeypatch)
    entered, release, rediscovery = threading.Event(), threading.Event(), threading.Event()
    managers = []

    class SlowPolicyManager(WirelessManager):
        def __init__(self, ubus, username="root"):
            super().__init__(ubus, username)
            self._cached_max_stas = 19
            self.has_fan_hardware = lambda: False
            managers.append(self)

        def discover_existing_vifs(self):
            discovered = super().discover_existing_vifs()
            if len(managers) == 2:
                rediscovery.set()
            return discovered

        def ensure_policy_routes(self, *, bindings=None, force_commit=False):
            result = super().ensure_policy_routes(bindings=bindings, force_commit=force_commit)
            if len(managers) == 1:
                entered.set()
                assert release.wait(5), "test did not release successful old repair"
            return result

    monkeypatch.setattr(session_mod, "UbusClient", lambda **kwargs: client)
    monkeypatch.setattr(session_mod, "WirelessManager", SlowPolicyManager)
    first = session.connect("h", "root", "pw")
    try:
        assert entered.wait(2), "first connect never finished its device write"
        session.disconnect()
        second = session.connect("h", "root", "pw")
        assert rediscovery.wait(2), "new connect never discovered the same VIF"
        release.set()
        wait_job(first)
        wait_job(second)
    finally:
        release.set()
        if 'second' in locals():
            wait_job(second)
        wait_job(first)

    assert session.vif_indices == {"radio0": [0]}
    assert session.manager is managers[-1]
    assert session._poller is not None and session._poller.is_alive()
    assert session._policy_binding_snapshot == {0: ("192.168.88.10", "192.168.88.1")}
    session._stop_polling()


def test_old_disconnect_cleanup_cannot_clear_or_republish_new_connection(monkeypatch):
    session, client, manager = make_lease_policy_session(monkeypatch)
    entered, release = threading.Event(), threading.Event()
    old_poller = session._poller
    state_events = []
    original_publish = session.events.publish

    def publish(event):
        if event.get("type") == "state":
            state_events.append(event)
        original_publish(event)

    def slow_stop():
        if threading.current_thread() is teardown:
            entered.set()
            assert release.wait(5), "test did not release old simulation teardown"

    teardown = threading.Thread(target=session.disconnect)
    monkeypatch.setattr(session.events, "publish", publish)
    session.simulations["wireless"] = SimpleNamespace(running=True, stop=slow_stop)
    teardown.start()
    new_poller = None
    try:
        assert entered.wait(2), "disconnect never reached old simulation cleanup"
        reconnected = WirelessManager(client)
        reconnected._cached_max_stas = 19
        reconnected.has_fan_hardware = lambda: False
        session._on_connected(reconnected, [], "new-host", "root", "pw")
        new_poller = session._poller
        release.set()
        teardown.join(timeout=5)
        assert not teardown.is_alive()

        assert session.manager is reconnected
        assert session._poller is new_poller and new_poller.is_alive()
        assert session.host == "new-host"
        assert state_events[-1]["connected"] is True
    finally:
        release.set()
        teardown.join(timeout=5)
        for worker in (old_poller, new_poller, session._poller):
            if worker is not None:
                worker.stop()
                worker.wake()
                worker.join(timeout=5)
                assert not worker.is_alive()


def test_replaced_manager_invalidates_old_direct_attach(monkeypatch):
    session, old_client, old_manager = make_lease_policy_session(monkeypatch)
    old_poller = session._poller
    entered, release = threading.Event(), threading.Event()
    errors = []

    class SlowWiredDiscovery(FakeWiredManager):
        def discover_existing(self):
            if self.client is old_client:
                entered.set()
                assert release.wait(5), "test did not release old wired discovery"
            return super().discover_existing()

    def attach_old():
        try:
            session._on_connected(old_manager, [], "old-host", "root", "pw")
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(session_mod, "WiredManager", SlowWiredDiscovery)
    attaching = threading.Thread(target=attach_old)
    attaching.start()
    new_poller = None
    try:
        assert entered.wait(2), "old attach never reached wired discovery"
        new_client = LeaseUbus()
        new_manager = WirelessManager(new_client)
        new_manager._cached_max_stas = 19
        new_manager.has_fan_hardware = lambda: False
        session._on_connected(new_manager, [], "new-host", "root", "pw")
        new_poller = session._poller
        release.set()
        attaching.join(timeout=5)

        assert not attaching.is_alive()
        assert not errors
        assert session.manager is new_manager
        assert session.wired_manager.client is new_client
        assert session.host == "new-host"
    finally:
        release.set()
        attaching.join(timeout=5)
        for worker in (old_poller, new_poller, session._poller):
            if worker is not None:
                worker.stop()
                worker.wake()
                worker.join(timeout=5)
                assert not worker.is_alive()
