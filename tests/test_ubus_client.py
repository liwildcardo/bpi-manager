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
