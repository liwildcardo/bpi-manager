"""Tests for ubus JSON-RPC client."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from bpi_vif_manager.ubus_client import UbusAuthError, UbusClient


class FakeUbusHandler(BaseHTTPRequestHandler):
    """Minimal ubus JSON-RPC server for testing (ubus HTTP API format)."""

    session_counter = 0
    valid_sessions: set[str] = set()

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        method = body.get("method", "")
        params = body.get("params", [])

        if method == "call" and len(params) >= 3:
            # ubus HTTP format: [session_token, object, method, params_dict]
            session_token = params[0]
            obj = params[1]
            obj_method = params[2]
            obj_params = params[3] if len(params) > 3 else {}

            if obj == "session" and obj_method == "login":
                username = obj_params.get("username", "")
                password = obj_params.get("password", "")
                if username == "root" and password == "testpass":
                    FakeUbusHandler.session_counter += 1
                    token = f"session_{FakeUbusHandler.session_counter}"
                    FakeUbusHandler.valid_sessions.add(token)
                    self._respond(body["id"], [0, {"ubus_rpc_session": token}])
                else:
                    self._respond(body["id"], [6, {}])
            elif session_token in FakeUbusHandler.valid_sessions:
                self._respond(body["id"], [0, {}])
            else:
                self._respond(body["id"], [6, {}])
        else:
            self._respond(body["id"], [-1, {}])

    def _respond(self, req_id, result):
        resp = json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(resp.encode())

    def log_message(self, format, *args):
        pass  # Suppress log output during tests


@pytest.fixture
def ubus_server():
    """Start a fake ubus server and return its URL."""
    FakeUbusHandler.valid_sessions.clear()
    server = HTTPServer(("127.0.0.1", 0), FakeUbusHandler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"127.0.0.1:{port}"
    server.shutdown()


@pytest.fixture
def client(ubus_server) -> UbusClient:
    host, port = ubus_server.split(":")
    return UbusClient(host=host, port=int(port))


class TestUbusClientLogin:
    def test_login_success(self, client: UbusClient):
        result = client.login("root", "testpass")
        assert result is True
        assert client.is_connected
        assert client.session_token is not None

    def test_login_failure(self, client: UbusClient):
        result = client.login("root", "wrongpass")
        assert result is False
        assert not client.is_connected
        assert client.session_token is None

    def test_login_raises_on_connection_failure(self, client: UbusClient, monkeypatch):
        """Transport errors must propagate, not masquerade as auth failure."""
        from bpi_vif_manager.ubus_client import UbusError

        def boom(*args, **kwargs):
            raise UbusError(10, "Connection failed: timed out")

        monkeypatch.setattr(client, "_raw_call", boom)
        with pytest.raises(UbusError, match="Connection failed"):
            client.login("root", "pw")

    def test_login_raises_on_jsonrpc_error(self, client: UbusClient, monkeypatch):
        """JSON-RPC level errors (e.g. missing uhttpd-mod-ubus) must propagate."""
        from bpi_vif_manager.ubus_client import UbusError

        def boom(*args, **kwargs):
            raise UbusError(-32601, "Method not found")

        monkeypatch.setattr(client, "_raw_call", boom)
        with pytest.raises(UbusError, match="Method not found"):
            client.login("root", "pw")

    def test_login_still_false_on_permission_denied(self, client: UbusClient, monkeypatch):
        """ubus status 6 = wrong credentials -> False (auth failure path)."""
        from bpi_vif_manager.ubus_client import UbusError

        def boom(*args, **kwargs):
            raise UbusError(6, "Permission denied")

        monkeypatch.setattr(client, "_raw_call", boom)
        assert client.login("root", "bad") is False


class TestUbusClientCall:
    def test_call_without_login_raises(self, client: UbusClient):
        with pytest.raises(UbusAuthError):
            client.call("network.wireless", "status")

    def test_call_after_login(self, client: UbusClient):
        client.login("root", "testpass")
        result = client.call("network.wireless", "status")
        assert isinstance(result, dict)

    def test_call_after_login_returns_dict(self, client: UbusClient):
        client.login("root", "testpass")
        result = client.call("ubus", "list")
        assert isinstance(result, dict)


class TestUbusClientUci:
    def test_uci_get_section(self, client: UbusClient):
        client.login("root", "testpass")
        result = client.uci_get("wireless", "radio0")
        assert isinstance(result, dict) or isinstance(result, list)

    def test_uci_add_returns_section_name(self, client: UbusClient):
        client.login("root", "testpass")
        result = client.uci_add(
            "wireless",
            "wifi-iface",
            "vif_test",
            {"device": "radio0", "mode": "sta", "ssid": "TestSSID"},
        )
        assert result is not None

    def test_uci_commit(self, client: UbusClient):
        client.login("root", "testpass")
        result = client.uci_commit("wireless")
        assert result is True

class TestUbusClientSessionExpiry:
    """rpcd expires idle ubus sessions (~300 s): the client must re-login once."""

    def test_call_relogin_after_session_expired(self, client: UbusClient):
        assert client.login("root", "testpass") is True
        old_token = client.session_token
        # Simulate rpcd expiring the idle session on the router.
        FakeUbusHandler.valid_sessions.discard(old_token)
        before = FakeUbusHandler.session_counter

        result = client.call("network.wireless", "status")

        assert isinstance(result, dict)
        assert client.session_token != old_token
        assert FakeUbusHandler.session_counter == before + 1
        # The refreshed token is the one used from now on.
        assert FakeUbusHandler.valid_sessions == {client.session_token}

    def test_expired_session_with_rejected_credentials_raises(self, client: UbusClient):
        from bpi_vif_manager.ubus_client import UbusError

        assert client.login("root", "testpass") is True
        FakeUbusHandler.valid_sessions.clear()  # expire on the router
        client._password = "stale-wrong"  # noqa: SLF001 - stored credential no longer valid

        with pytest.raises(UbusError):
            client.call("network.wireless", "status")
        assert client.session_token is None

    def test_non_permission_error_does_not_re_login(self, client: UbusClient, monkeypatch):
        from bpi_vif_manager.ubus_client import UbusError

        assert client.login("root", "testpass") is True
        calls: list[str] = []

        def raw(method: str, params: list):
            calls.append(method)
            raise UbusError(3, "Method not found")

        monkeypatch.setattr(client, "_raw_call", raw)
        with pytest.raises(UbusError, match="Method not found"):
            client.call("network.wireless", "status")
        assert calls == ["call"]  # no re-login attempt

    def test_no_re_login_without_stored_credentials(self, client: UbusClient, monkeypatch):
        from bpi_vif_manager.ubus_client import UbusError

        client.session_token = "expired-token"  # logged in elsewhere; no stored credentials
        attempts: list[list] = []

        def raw(method: str, params: list):
            attempts.append(params)
            raise UbusError(6, "Access denied")

        monkeypatch.setattr(client, "_raw_call", raw)
        with pytest.raises(UbusError):
            client.call("iwinfo", "scan", {"device": "phy1"})
        assert len(attempts) == 1  # original error propagates, no retry loop

    def test_jsonrpc_access_denied_is_treated_as_expired_session(
        self, client: UbusClient, monkeypatch
    ):
        from bpi_vif_manager.ubus_client import UbusError

        assert client.login("root", "testpass") is True
        calls: list[list] = []

        def raw(method: str, params: list):
            calls.append(params)
            if params[1] == "session" and params[2] == "login":
                return {"ubus_rpc_session": "fresh-token"}  # the re-login succeeds
            if len(calls) == 1:
                raise UbusError(-32002, "Access denied")  # rpcd JSON-RPC error on expired session
            return {"results": []}

        monkeypatch.setattr(client, "_raw_call", raw)
        assert client.call("iwinfo", "scan", {"device": "phy1"}) == {"results": []}
        assert client.session_token == "fresh-token"
        assert calls[2][1:] == ["iwinfo", "scan", {"device": "phy1"}]
