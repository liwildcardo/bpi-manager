"""ubus JSON-RPC client for OpenWrt."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request


class UbusError(Exception):
    """Raised when a ubus call returns a non-zero status code."""

    def __init__(self, status_code: int, message: str = ""):
        self.status_code = status_code
        super().__init__(message or f"ubus error: status {status_code}")


class UbusAuthError(UbusError):
    """Raised when ubus call is attempted without authentication."""

    def __init__(self) -> None:
        super().__init__(6, "Not authenticated. Call login() first.")


UBUS_STATUS = {
    0: "OK",
    1: "Invalid command",
    2: "Invalid argument",
    3: "Method not found",
    4: "Not found",
    5: "No data",
    6: "Permission denied",
    7: "Timeout",
    8: "Not supported",
    9: "Unknown error",
    10: "Connection failed",
}


class UbusClient:
    """HTTP JSON-RPC client for OpenWrt ubus."""

    def __init__(self, host: str, port: int = 80):
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}/ubus"
        self.session_token: str | None = None
        self._request_id = 0
        self._username = ""
        self._password = ""
        self._auth_lock = threading.Lock()

    @property
    def is_connected(self) -> bool:
        return self.session_token is not None

    _UNAUTHENTICATED_TOKEN = "00000000000000000000000000000000"

    def login(self, username: str, password: str) -> bool:
        """Authenticate with ubus and store session token.

        Returns False only for credential-level rejection (ubus status such
        as PERMISSION_DENIED). Transport and protocol failures propagate as
        UbusError — swallowing them made an unreachable device look like a
        wrong password ("认证失败" for a dead link).
        """
        self._request_id = 0
        self.session_token = None
        try:
            result = self._raw_call(
                "call",
                [
                    self._UNAUTHENTICATED_TOKEN,
                    "session",
                    "login",
                    {"username": username, "password": password},
                ],
            )
            if isinstance(result, dict) and "ubus_rpc_session" in result:
                self.session_token = result["ubus_rpc_session"]
                self._username = username
                self._password = password
                return True
            return False
        except UbusError as e:
            # status_code 10 = CONNECTION_FAILED (local or device reported);
            # negative codes = JSON-RPC level errors (e.g. missing
            # uhttpd-mod-ubus). Both are infrastructure problems, not
            # credential problems.
            if e.status_code == 10 or e.status_code < 0:
                raise
            return False

    @staticmethod
    def _is_session_expired(error: UbusError) -> bool:
        """True when the router rejected the call because the session is gone.

        rpcd expires an idle ubus session (``timeout`` 300 s by default on
        OpenWrt): the next call then fails with ubus status 6 or a JSON-RPC
        "Access denied" error.  A stop/restart of rpcd or a router reboot has
        the same effect.  A genuine ACL denial looks identical, so the caller
        only retries once with fresh credentials.
        """
        if error.status_code == 6:
            return True
        text = str(error).lower()
        return "access denied" in text or "permission denied" in text

    def _call_with_token(
        self, token: str, obj: str, method: str, params: dict | list | None
    ) -> dict | list:
        call_params: list = [token, obj, method, params if params is not None else {}]
        return self._raw_call("call", call_params)

    def call(self, obj: str, method: str, params: dict | list | None = None) -> dict | list:
        """Make a ubus call. Raises UbusAuthError if not logged in.

        An idle ubus session expires on the router (rpcd timeout ~300 s), so a
        device that nobody polls would start answering "Access denied" to
        every call.  On such a rejection re-authenticate with the credentials
        of the last successful ``login`` and retry the call once.
        """
        token = self.session_token
        if not token:
            raise UbusAuthError()
        try:
            return self._call_with_token(token, obj, method, params)
        except UbusError as e:
            if not self._is_session_expired(e) or not self._username:
                raise
            with self._auth_lock:
                if self.session_token == token:
                    if not self.login(self._username, self._password):
                        raise
                new_token = self.session_token
            if not new_token:
                raise
            return self._call_with_token(new_token, obj, method, params)

    def _raw_call(self, method: str, params: list) -> dict | list:
        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params,
        }

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as e:
            raise UbusError(10, f"Connection failed: {e}") from e

        # Handle JSON-RPC level errors (e.g. "Method not found", "Access denied")
        if "error" in body:
            err = body["error"]
            raise UbusError(err.get("code", -1), err.get("message", "JSON-RPC error"))

        result = body.get("result", [])
        if isinstance(result, list) and len(result) > 0:
            status = result[0]
            if status != 0:
                status_name = UBUS_STATUS.get(status, "Unknown")
                raise UbusError(status, f"ubus error {status} ({status_name})")
            if len(result) > 1:
                return result[1]
        return result

    # ------------------------------------------------------------------
    # UCI helper methods
    # ------------------------------------------------------------------

    def uci_get(self, config: str, section: str | None = None, option: str | None = None) -> dict:
        """Get UCI config, section, or option value."""
        params: dict = {"config": config}
        if section:
            params["section"] = section
        if option:
            params["option"] = option
        result = self.call("uci", "get", params)
        return result if isinstance(result, dict) else {}

    def uci_add(self, config: str, type_: str, name: str, values: dict | None = None) -> str:
        """Add a new UCI section. Returns the assigned section name."""
        params: dict = {"config": config, "type": type_, "name": name}
        if values:
            params["values"] = values
        result = self.call("uci", "add", params)
        if isinstance(result, dict) and "section" in result:
            return result["section"]
        return name

    def uci_set(self, config: str, section: str, values: dict) -> bool:
        """Set values on a UCI section."""
        params: dict = {"config": config, "section": section, "values": values}
        self.call("uci", "set", params)
        return True

    def uci_delete(self, config: str, section: str, option: str | None = None) -> bool:
        """Delete a UCI section or option."""
        params: dict = {"config": config, "section": section}
        if option:
            params["option"] = option
        self.call("uci", "delete", params)
        return True

    def uci_commit(self, config: str) -> bool:
        """Commit pending UCI changes."""
        self.call("uci", "commit", {"config": config})
        return True
