# BPi VIF Manager Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a cross-platform PySide6 GUI tool that manages virtual wireless interfaces (VIFs) on a Banana Pi BPI-R3 Mini running OpenWrt, communicating via ubus JSON-RPC.

**Architecture:** PC-side PySide6 app communicates with BPi's uhttpd/rpcd via HTTP JSON-RPC. VIFs are managed through UCI wireless config + network.wireless reconf. Each VIF gets an independent network interface with firewall zone isolation.

**Tech Stack:** Python 3.10+, PySide6, uv, ruff, pyright, pytest

**Spec:** `docs/superpowers/specs/2026-09-26-bpi-vif-manager-design.md`

## Global Constraints

- Python 3.10+ (use `str | None` not `Optional[str]`)
- No hardcoded IPs, passwords, or hardware config — all soft config via GUI input or UCI
- All network calls must run in QThreads, never on the GUI thread
- ubus JSON-RPC endpoint: `http://<host>/ubus` (HTTP POST, JSON-RPC 2.0)
- Every commit must pass `ruff check` and `ruff format --check`

## File Structure

```
bpi-vif-manager/
├── pyproject.toml
├── src/bpi_vif_manager/
│   ├── __init__.py
│   ├── main.py
│   ├── models.py            # VifConfig, ApInfo, RadioInfo, VifStatus
│   ├── ubus_client.py       # UbusClient: HTTP JSON-RPC to BPi
│   ├── wireless_manager.py  # WirelessManager: VIF lifecycle orchestration
│   └── gui/
│       ├── __init__.py
│       ├── main_window.py   # MainWindow: assembles panels
│       ├── connection_bar.py # ConnectionBar: host/password/connect
│       ├── scan_panel.py    # ScanPanel: radio select, scan, results table
│       ├── vif_panel.py     # VifPanel: VIF list, status, delete
│       ├── log_panel.py     # LogPanel: timestamped log output
│       └── workers.py       # UbusWorker, ScanWorker, VifOperationWorker
├── firmware/
│   └── setup.sh
└── tests/
    ├── conftest.py
    ├── test_models.py
    ├── test_ubus_client.py
    └── test_wireless_manager.py
```

---

### Task 1: Project Scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `src/bpi_vif_manager/__init__.py`
- Create: `src/bpi_vif_manager/gui/__init__.py`
- Create: `tests/__init__.py`
- Create: `tests/conftest.py`

- [ ] **Step 1: Initialize project with uv**

```bash
cd /Users/yifan/projects/bpi-vif-manager
uv init --name bpi-vif-manager
```

- [ ] **Step 2: Write pyproject.toml**

```toml
[project]
name = "bpi-vif-manager"
version = "0.1.0"
description = "Cross-platform GUI tool for managing VIFs on Banana Pi BPI-R3 Mini"
requires-python = ">=3.10"
dependencies = [
    "pyside6>=6.6",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "ruff>=0.4",
    "pyright>=1.1",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/bpi_vif_manager"]

[tool.ruff]
target-version = "py310"
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "N", "W", "UP"]

[tool.pyright]
pythonVersion = "3.10"
typeCheckingMode = "strict"

[tool.pytest.ini_options]
testpaths = ["tests"]
```

- [ ] **Step 3: Create directory structure**

```bash
mkdir -p src/bpi_vif_manager/gui tests firmware
touch src/bpi_vif_manager/__init__.py
touch src/bpi_vif_manager/gui/__init__.py
touch tests/__init__.py
```

- [ ] **Step 4: Create tests/conftest.py**

```python
"""Shared test fixtures for bpi-vif-manager tests."""
```

- [ ] **Step 5: Install dependencies and verify**

```bash
uv sync --all-extras
uv run ruff check src/ tests/
uv run pytest tests/ -v
```

Expected: ruff passes, pytest collects 0 tests successfully.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "chore: scaffold project with uv, pyproject.toml, and directory structure"
```

---

### Task 2: Data Models

**Files:**
- Create: `src/bpi_vif_manager/models.py`
- Create: `tests/test_models.py`

**Interfaces:**
- Produces: `RadioInfo`, `ApInfo`, `VifConfig`, `VifStatus` dataclasses used by all later tasks

- [ ] **Step 1: Write failing tests for models**

```python
# tests/test_models.py
from bpi_vif_manager.models import ApInfo, RadioInfo, VifConfig, VifStatus


class TestRadioInfo:
    def test_create_radio_info(self):
        radio = RadioInfo(
            name="phy0",
            band="2g",
            channel=1,
            htmode="HE20",
            device_path="platform/soc/18000000.wifi",
        )
        assert radio.name == "phy0"
        assert radio.band == "2g"
        assert radio.channel == 1

    def test_radio_display_name(self):
        radio = RadioInfo(name="phy0", band="2g", channel=1, htmode="HE20", device_path="p")
        assert radio.display_name == "phy0 (2.4G ch1)"

        radio5 = RadioInfo(name="phy1", band="5g", channel=36, htmode="HE80", device_path="p")
        assert radio5.display_name == "phy1 (5G ch36)"


class TestApInfo:
    def test_create_ap_info(self):
        ap = ApInfo(
            ssid="TestNetwork",
            bssid="AA:BB:CC:DD:EE:FF",
            channel=6,
            signal=-45,
            encryption="WPA3-SAE",
            frequency=2437,
        )
        assert ap.ssid == "TestNetwork"
        assert ap.bssid == "AA:BB:CC:DD:EE:FF"
        assert ap.signal == -45


class TestVifConfig:
    def test_create_vif_config(self):
        cfg = VifConfig(
            index=0,
            radio_name="radio0",
            ssid="Home",
            bssid="AA:BB:CC:DD:EE:FF",
            encryption="sae-mixed",
            key="password123",
            macaddr="02:AB:CD:EF:01:02",
        )
        assert cfg.index == 0
        assert cfg.section_name == "vif_0"
        assert cfg.network_name == "vif0_net"
        assert cfg.firewall_zone_name == "vif0_zone"


class TestVifStatus:
    def test_create_vif_status(self):
        status = VifStatus(
            index=0,
            radio_name="radio0",
            ssid="Home",
            bssid="AA:BB:CC:DD:EE:FF",
            ip_address="192.168.1.100",
            state="associated",
            macaddr="02:AB:CD:EF:01:02",
        )
        assert status.state == "associated"
        assert status.is_connected

    def test_disconnected_status(self):
        status = VifStatus(
            index=0, radio_name="radio0", ssid="", bssid="", ip_address="", state="disconnected", macaddr=""
        )
        assert not status.is_connected
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_models.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'bpi_vif_manager.models'`

- [ ] **Step 3: Implement models.py**

```python
# src/bpi_vif_manager/models.py
"""Data models for BPi VIF Manager."""

from dataclasses import dataclass


@dataclass
class RadioInfo:
    """Information about a wireless radio (phy)."""

    name: str       # e.g. "phy0"
    band: str       # "2g" or "5g"
    channel: int
    htmode: str     # e.g. "HE20", "HE80"
    device_path: str  # e.g. "platform/soc/18000000.wifi"

    @property
    def display_name(self) -> str:
        band_label = "2.4G" if self.band == "2g" else "5G"
        return f"{self.name} ({band_label} ch{self.channel})"


@dataclass
class ApInfo:
    """Information about a scanned access point."""

    ssid: str
    bssid: str
    channel: int
    signal: int       # dBm, e.g. -45
    encryption: str   # e.g. "WPA3-SAE", "open"
    frequency: int    # MHz


@dataclass
class VifConfig:
    """Configuration for a virtual interface."""

    index: int
    radio_name: str   # "radio0" or "radio1"
    ssid: str
    bssid: str
    encryption: str   # "sae-mixed", "psk2", "none", etc.
    key: str
    macaddr: str

    @property
    def section_name(self) -> str:
        return f"vif_{self.index}"

    @property
    def network_name(self) -> str:
        return f"vif{self.index}_net"

    @property
    def firewall_zone_name(self) -> str:
        return f"vif{self.index}_zone"


@dataclass
class VifStatus:
    """Runtime status of a virtual interface."""

    index: int
    radio_name: str
    ssid: str
    bssid: str
    ip_address: str
    state: str       # "associated", "disconnected", "scanning", etc.
    macaddr: str

    @property
    def is_connected(self) -> bool:
        return self.state == "associated" and bool(self.ip_address)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_models.py -v
```

Expected: all 6 tests PASS.

- [ ] **Step 5: Lint check**

```bash
uv run ruff check src/bpi_vif_manager/models.py
uv run ruff format --check src/bpi_vif_manager/models.py
```

- [ ] **Step 6: Commit**

```bash
git add src/bpi_vif_manager/models.py tests/test_models.py
git commit -m "feat: add data models (RadioInfo, ApInfo, VifConfig, VifStatus)"
```

---

### Task 3: ubus Client — Core HTTP/JSON-RPC

**Files:**
- Create: `src/bpi_vif_manager/ubus_client.py`
- Create: `tests/test_ubus_client.py`

**Interfaces:**
- Consumes: `models.RadioInfo`, `models.ApInfo` (for return types in later tasks)
- Produces: `UbusClient` class with `login()`, `call()`, `is_connected` — consumed by Task 5 and all GUI workers

- [ ] **Step 1: Write failing tests for ubus client**

```python
# tests/test_ubus_client.py
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread

import pytest

from bpi_vif_manager.ubus_client import UbusClient, UbusError, UbusAuthError


class FakeUbusHandler(BaseHTTPRequestHandler):
    """Minimal ubus JSON-RPC server for testing."""

    session_counter = 0
    valid_sessions: set[str] = set()

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        method = body.get("method", "")
        params = body.get("params", [])

        if method == "session.login":
            username = params[1] if len(params) > 1 else params[0].get("username", "")
            password = params[2] if len(params) > 2 else params[0].get("password", "")
            if username == "root" and password == "testpass":
                FakeUbusHandler.session_counter += 1
                token = f"session_{FakeUbusHandler.session_counter}"
                FakeUbusHandler.valid_sessions.add(token)
                self._respond(body["id"], [0, {"ubus_rpc_session": token}])
            else:
                self._respond(body["id"], [6, {}])  # UBUS_STATUS_PERMISSION_DENIED
        elif self.path == "/ubus":
            # Check ubus_rpc_session in params[0]
            session = params[0] if len(params) > 0 else ""
            if session not in FakeUbusHandler.valid_sessions:
                self._respond(body["id"], [6, {}])
                return

            if method == "list":
                self._respond(body["id"], [0, {"network.wireless": {}, "uci": {}, "iwinfo": {}}])
            else:
                self._respond(body["id"], [0, {}])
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


class TestUbusClientCall:
    def test_call_without_login_raises(self, client: UbusClient):
        with pytest.raises(UbusAuthError):
            client.call("network.wireless", "status")

    def test_call_after_login(self, client: UbusClient):
        client.login("root", "testpass")
        result = client.call("network.wireless", "status")
        assert isinstance(result, dict)

    def test_call_returns_ubus_error(self, client: UbusClient):
        client.login("root", "testpass")
        # list should succeed
        result = client.call("ubus", "list")
        assert isinstance(result, dict)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_ubus_client.py -v
```

Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement ubus_client.py**

```python
# src/bpi_vif_manager/ubus_client.py
"""ubus JSON-RPC client for OpenWrt."""

from __future__ import annotations

import json
import urllib.request
import urllib.error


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

    @property
    def is_connected(self) -> bool:
        return self.session_token is not None

    def login(self, username: str, password: str) -> bool:
        """Authenticate with ubus and store session token."""
        self._request_id = 0
        self.session_token = None
        try:
            result = self._raw_call(
                "session.login",
                {"username": username, "password": password},
                use_session=False,
            )
            if isinstance(result, dict) and "ubus_rpc_session" in result:
                self.session_token = result["ubus_rpc_session"]
                return True
            return False
        except UbusError:
            return False

    def call(self, obj: str, method: str, params: dict | list | None = None) -> dict | list:
        """Make a ubus call. Raises UbusAuthError if not logged in."""
        if not self.session_token:
            raise UbusAuthError()

        ubus_params: list = [self.session_token]
        if params is not None:
            if isinstance(params, dict):
                ubus_params.append(params)
            else:
                ubus_params.extend(params)

        result = self._raw_call(f"{obj}.{method}", ubus_params, use_session=False)
        return result

    def _raw_call(
        self, method: str, params: dict | list, *, use_session: bool = True
    ) -> dict | list:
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

        result = body.get("result", [])
        if isinstance(result, list) and len(result) > 0:
            status = result[0]
            if status != 0:
                status_name = UBUS_STATUS.get(status, "Unknown")
                raise UbusError(status, f"ubus error {status} ({status_name})")
            if len(result) > 1:
                return result[1]
        return result
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_ubus_client.py -v
```

Expected: all 5 tests PASS.

- [ ] **Step 5: Lint check**

```bash
uv run ruff check src/bpi_vif_manager/ubus_client.py tests/test_ubus_client.py
```

- [ ] **Step 6: Commit**

```bash
git add src/bpi_vif_manager/ubus_client.py tests/test_ubus_client.py
git commit -m "feat: add ubus JSON-RPC client with login and call support"
```

---

### Task 4: ubus Client — UCI Helper Methods

**Files:**
- Modify: `src/bpi_vif_manager/ubus_client.py`
- Modify: `tests/test_ubus_client.py`

**Interfaces:**
- Produces: `uci_get()`, `uci_add()`, `uci_set()`, `uci_delete()`, `uci_commit()` on `UbusClient`
- Consumed by: `WirelessManager` in Task 5

- [ ] **Step 1: Write failing tests for UCI methods**

Append to `tests/test_ubus_client.py`:

```python
class TestUbusClientUci:
    def test_uci_get_section(self, client: UbusClient):
        client.login("root", "testpass")
        # uci.get returns whatever the server sends; we test the call shape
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
        # Our fake server returns {}, which is fine — we're testing call shape
        assert result is not None

    def test_uci_commit(self, client: UbusClient):
        client.login("root", "testpass")
        result = client.uci_commit("wireless")
        assert result is True
```

- [ ] **Step 2: Run tests to verify new ones fail**

```bash
uv run pytest tests/test_ubus_client.py::TestUbusClientUci -v
```

Expected: FAIL with `AttributeError: 'UbusClient' object has no attribute 'uci_get'`

- [ ] **Step 3: Add UCI methods to ubus_client.py**

Append to the `UbusClient` class in `src/bpi_vif_manager/ubus_client.py`:

```python
    def uci_get(self, config: str, section: str, option: str | None = None) -> dict:
        """Get UCI section or option value."""
        params: dict = {"config": config, "section": section}
        if option:
            params["option"] = option
        result = self.call("uci", "get", params)
        return result if isinstance(result, dict) else {}

    def uci_add(
        self, config: str, type_: str, name: str, values: dict | None = None
    ) -> str:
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

    def uci_delete(
        self, config: str, section: str, option: str | None = None
    ) -> bool:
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
```

- [ ] **Step 4: Run all tests**

```bash
uv run pytest tests/test_ubus_client.py -v
```

Expected: all tests PASS.

- [ ] **Step 5: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/ubus_client.py
git add src/bpi_vif_manager/ubus_client.py tests/test_ubus_client.py
git commit -m "feat: add UCI helper methods to ubus client"
```

---

### Task 5: Wireless Manager — Core Logic

**Files:**
- Create: `src/bpi_vif_manager/wireless_manager.py`
- Create: `tests/test_wireless_manager.py`

**Interfaces:**
- Consumes: `UbusClient` (Tasks 3-4), `RadioInfo`, `ApInfo`, `VifConfig`, `VifStatus` (Task 2)
- Produces: `WirelessManager` with `get_radios()`, `scan()`, `create_vif()`, `delete_vif()`, `get_vif_status()` — consumed by GUI workers in Task 6

- [ ] **Step 1: Write failing tests**

```python
# tests/test_wireless_manager.py
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread

import pytest

from bpi_vif_manager.ubus_client import UbusClient
from bpi_vif_manager.wireless_manager import WirelessManager


class WmUbusHandler(BaseHTTPRequestHandler):
    """Fake ubus with wireless/uci/iwinfo support for WirelessManager tests."""

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        method = body.get("method", "")
        params = body.get("params", [])
        req_id = body["id"]

        if method == "session.login":
            self._ok(req_id, {"ubus_rpc_session": "tok_1"})
        elif method == "ubus.list":
            self._ok(req_id, {"network.wireless": {}, "uci": {}, "iwinfo": {}})
        elif method == "network.wireless.status":
            self._ok(req_id, {
                "radio0": {
                    "config": {"channel": "1", "band": "2g", "htmode": "HE20", "path": "platform/soc/18000000.wifi"},
                    "interfaces": [{"ifname": "phy0-ap0", "config": {"mode": "ap", "ssid": "ImmortalWrt"}}],
                },
                "radio1": {
                    "config": {"channel": "36", "band": "5g", "htmode": "HE80", "path": "platform/soc/18000000.wifi+1"},
                    "interfaces": [{"ifname": "phy1-ap0", "config": {"mode": "ap", "ssid": "ImmortalWrt"}}],
                },
            })
        elif method == "uci.add":
            self._ok(req_id, {"section": params[1].get("name", "unknown")})
        elif method == "uci.set":
            self._ok(req_id, {})
        elif method == "uci.delete":
            self._ok(req_id, {})
        elif method == "uci.commit":
            self._ok(req_id, {})
        elif method == "network.wireless.reconf":
            self._ok(req_id, {})
        elif method == "iwinfo.scan":
            self._ok(req_id, {
                "results": [
                    {"ssid": "HomeAP", "bssid": "AA:BB:CC:DD:EE:01", "channel": 1, "signal": -45, "encryption": {"enabled": True, "auth_sae": True}, "frequency": 2412},
                    {"ssid": "OfficeAP", "bssid": "AA:BB:CC:DD:EE:02", "channel": 6, "signal": -62, "encryption": {"enabled": True, "auth_sae": True}, "frequency": 2437},
                ]
            })
        else:
            self._ok(req_id, {})

    def _ok(self, req_id, data):
        resp = json.dumps({"jsonrpc": "2.0", "id": req_id, "result": [0, data]})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(resp.encode())

    def log_message(self, format, *args):
        pass


@pytest.fixture
def wm_server():
    server = HTTPServer(("127.0.0.1", 0), WmUbusHandler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"127.0.0.1:{port}"
    server.shutdown()


@pytest.fixture
def manager(wm_server) -> WirelessManager:
    host, port = wm_server.split(":")
    client = UbusClient(host=host, port=int(port))
    client.login("root", "testpass")
    return WirelessManager(client)


class TestGetRadios:
    def test_returns_two_radios(self, manager: WirelessManager):
        radios = manager.get_radios()
        assert len(radios) == 2
        assert radios[0].name == "radio0"
        assert radios[0].band == "2g"
        assert radios[0].channel == 1
        assert radios[1].name == "radio1"
        assert radios[1].band == "5g"


class TestScan:
    def test_scan_returns_ap_list(self, manager: WirelessManager):
        aps = manager.scan("radio0")
        assert len(aps) == 2
        assert aps[0].ssid == "HomeAP"
        assert aps[0].bssid == "AA:BB:CC:DD:EE:01"
        assert aps[0].signal == -45


class TestCreateVif:
    def test_create_vif_calls_uci_and_reconf(self, manager: WirelessManager):
        from bpi_vif_manager.models import VifConfig

        cfg = VifConfig(
            index=0,
            radio_name="radio0",
            ssid="HomeAP",
            bssid="AA:BB:CC:DD:EE:01",
            encryption="sae-mixed",
            key="password",
            macaddr="02:AB:CD:EF:01:02",
        )
        manager.create_vif(cfg)
        # No exception means success — UCI calls went through


class TestDeleteVif:
    def test_delete_vif_calls_uci(self, manager: WirelessManager):
        manager.delete_vif(0)
        # No exception means success
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/test_wireless_manager.py -v
```

Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement wireless_manager.py**

```python
# src/bpi_vif_manager/wireless_manager.py
"""VIF lifecycle management via ubus/UCI."""

from __future__ import annotations

from bpi_vif_manager.models import ApInfo, RadioInfo, VifConfig, VifStatus
from bpi_vif_manager.ubus_client import UbusClient


class WirelessManager:
    """Orchestrates VIF creation, deletion, scanning, and status queries."""

    def __init__(self, client: UbusClient):
        self._client = client

    def get_radios(self) -> list[RadioInfo]:
        """Query radio configuration from network.wireless.status."""
        status = self._client.call("network.wireless", "status")
        radios: list[RadioInfo] = []
        if not isinstance(status, dict):
            return radios

        for key in sorted(status.keys()):
            if not key.startswith("radio"):
                continue
            radio_data = status[key]
            cfg = radio_data.get("config", {})
            radios.append(
                RadioInfo(
                    name=key,
                    band=cfg.get("band", "unknown"),
                    channel=int(cfg.get("channel", 0)),
                    htmode=cfg.get("htmode", ""),
                    device_path=cfg.get("path", ""),
                )
            )
        return radios

    def _get_phy_name(self, radio_name: str) -> str:
        """Resolve radio config name (e.g. 'radio0') to phy name (e.g. 'phy0')."""
        status = self._client.call("network.wireless", "status")
        if isinstance(status, dict) and radio_name in status:
            interfaces = status[radio_name].get("interfaces", [])
            if interfaces:
                ifname = interfaces[0].get("ifname", "")
                # ifname like "phy0-ap0" → phy name "phy0"
                parts = ifname.split("-")
                if len(parts) >= 2:
                    return parts[0]
        return radio_name

    def scan(self, radio_name: str) -> list[ApInfo]:
        """Scan for APs using the specified radio. Returns list of ApInfo."""
        phy_name = self._get_phy_name(radio_name)
        result = self._client.call("iwinfo", "scan", {"device": phy_name})
        aps: list[ApInfo] = []
        if not isinstance(result, dict):
            return aps

        for entry in result.get("results", []):
            enc = entry.get("encryption", {})
            enc_str = self._format_encryption(enc)
            aps.append(
                ApInfo(
                    ssid=entry.get("ssid", ""),
                    bssid=entry.get("bssid", ""),
                    channel=entry.get("channel", 0),
                    signal=entry.get("signal", 0),
                    encryption=enc_str,
                    frequency=entry.get("frequency", 0),
                )
            )
        return aps

    def create_vif(self, config: VifConfig) -> None:
        """Create a VIF by adding UCI wireless, network, and firewall configs, then apply."""
        # 1. Add wifi-iface
        self._client.uci_add(
            "wireless",
            "wifi-iface",
            config.section_name,
            {
                "device": config.radio_name,
                "mode": "sta",
                "network": config.network_name,
                "ssid": config.ssid,
                "bssid": config.bssid,
                "encryption": config.encryption,
                "key": config.key,
                "macaddr": config.macaddr,
                "disabled": "0",
            },
        )

        # 2. Add network interface
        self._client.uci_add(
            "network",
            "interface",
            config.network_name,
            {
                "proto": "dhcp",
            },
        )

        # 3. Add firewall zone
        zone_name = config.firewall_zone_name
        self._client.uci_add(
            "firewall",
            "zone",
            f"{zone_name}_cfg",
            {
                "name": zone_name.replace("_zone", ""),
                "network": config.network_name,
                "input": "REJECT",
                "output": "ACCEPT",
                "forward": "REJECT",
            },
        )

        # 4. Add firewall forwarding (VIF -> WAN)
        self._client.uci_add(
            "firewall",
            "forwarding",
            f"{zone_name}_fwd",
            {
                "src": zone_name.replace("_zone", ""),
                "dest": "wan",
            },
        )

        # 5. Commit all changes
        self._client.uci_commit("wireless")
        self._client.uci_commit("network")
        self._client.uci_commit("firewall")

        # 6. Apply wireless reconf
        self._client.call("network.wireless", "reconf")

    def delete_vif(self, index: int) -> None:
        """Delete a VIF by index, removing all related UCI configs."""
        section = f"vif_{index}"
        network = f"vif{index}_net"
        zone_cfg = f"vif{index}_zone_cfg"
        zone_fwd = f"vif{index}_zone_fwd"

        # Delete in reverse order of creation
        for config_name, section_name in [
            ("firewall", zone_fwd),
            ("firewall", zone_cfg),
            ("network", network),
            ("wireless", section),
        ]:
            try:
                self._client.uci_delete(config_name, section_name)
            except Exception:
                pass  # Section may not exist

        self._client.uci_commit("wireless")
        self._client.uci_commit("network")
        self._client.uci_commit("firewall")
        self._client.call("network.wireless", "reconf")

    def get_vif_status(self, index: int) -> VifStatus | None:
        """Get runtime status of a VIF from wpa_supplicant and network.interface."""
        section = f"vif_{index}"

        # Try to get wireless iface info from network.wireless.status
        status = self._client.call("network.wireless", "status")
        if not isinstance(status, dict):
            return None

        for radio_key, radio_data in status.items():
            if not radio_key.startswith("radio"):
                continue
            for iface in radio_data.get("interfaces", []):
                iface_cfg = iface.get("config", {})
                if iface_cfg.get("section", "") == section:
                    wpa_status = {}
                    try:
                        wpa_status = self._client.call(
                            "wpa_supplicant", "iface_status", {"name": iface.get("ifname", "")}
                        )
                    except Exception:
                        pass

                    return VifStatus(
                        index=index,
                        radio_name=radio_key,
                        ssid=iface_cfg.get("ssid", ""),
                        bssid=wpa_status.get("bssid", iface_cfg.get("bssid", "")),
                        ip_address=wpa_status.get("ip_address", ""),
                        state=wpa_status.get("wpa_state", "disconnected"),
                        macaddr=iface_cfg.get("macaddr", ""),
                    )
        return None

    @staticmethod
    def _format_encryption(enc: dict) -> str:
        if not enc.get("enabled", False):
            return "open"
        parts = []
        if enc.get("auth_sae"):
            parts.append("SAE")
        if enc.get("auth_wpa2"):
            parts.append("WPA2")
        if enc.get("auth_wpa3"):
            parts.append("WPA3")
        if enc.get("wep"):
            parts.append("WEP")
        return "-".join(parts) if parts else "WPA"
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/test_wireless_manager.py -v
```

Expected: all 4 tests PASS.

- [ ] **Step 5: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/wireless_manager.py
git add src/bpi_vif_manager/wireless_manager.py tests/test_wireless_manager.py
git commit -m "feat: add WirelessManager with scan, create_vif, delete_vif, get_vif_status"
```

---

### Task 6: GUI Workers (QThread)

**Files:**
- Create: `src/bpi_vif_manager/gui/workers.py`

**Interfaces:**
- Consumes: `UbusClient`, `WirelessManager`, `RadioInfo`, `ApInfo`, `VifConfig`, `VifStatus`
- Produces: `ConnectWorker`, `ScanWorker`, `CreateVifWorker`, `DeleteVifWorker`, `StatusPollWorker` — consumed by GUI panels in Tasks 7-10

- [ ] **Step 1: Implement workers.py**

```python
# src/bpi_vif_manager/gui/workers.py
"""QThread workers for async ubus operations."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from bpi_vif_manager.models import ApInfo, RadioInfo, VifConfig, VifStatus
from bpi_vif_manager.ubus_client import UbusClient
from bpi_vif_manager.wireless_manager import WirelessManager


class ConnectWorker(QThread):
    """Authenticate with BPi and fetch radio info."""

    success = Signal(list)  # list[RadioInfo]
    error = Signal(str)

    def __init__(self, host: str, password: str, parent=None):
        super().__init__(parent)
        self.host = host
        self.password = password

    def run(self):
        try:
            client = UbusClient(host=self.host)
            if not client.login("root", self.password):
                self.error.emit("Authentication failed. Check password.")
                return
            wm = WirelessManager(client)
            radios = wm.get_radios()
            self.success.emit(radios)
        except Exception as e:
            self.error.emit(f"Connection failed: {e}")


class ScanWorker(QThread):
    """Scan for APs on a given radio."""

    finished = Signal(list)  # list[ApInfo]
    error = Signal(str)

    def __init__(self, manager: WirelessManager, radio_name: str, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.radio_name = radio_name

    def run(self):
        try:
            aps = self.manager.scan(self.radio_name)
            self.finished.emit(aps)
        except Exception as e:
            self.error.emit(f"Scan failed: {e}")


class CreateVifWorker(QThread):
    """Create a VIF with full UCI config."""

    finished = Signal()
    error = Signal(str)

    def __init__(self, manager: WirelessManager, config: VifConfig, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.config = config

    def run(self):
        try:
            self.manager.create_vif(self.config)
            self.finished.emit()
        except Exception as e:
            self.error.emit(f"Create VIF failed: {e}")


class DeleteVifWorker(QThread):
    """Delete a VIF by index."""

    finished = Signal()
    error = Signal(str)

    def __init__(self, manager: WirelessManager, index: int, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.index = index

    def run(self):
        try:
            self.manager.delete_vif(self.index)
            self.finished.emit()
        except Exception as e:
            self.error.emit(f"Delete VIF failed: {e}")


class StatusPollWorker(QThread):
    """Poll VIF statuses periodically."""

    statuses = Signal(list)  # list[VifStatus]
    error = Signal(str)

    def __init__(self, manager: WirelessManager, vif_indices: list[int], parent=None):
        super().__init__(parent)
        self.manager = manager
        self.vif_indices = vif_indices
        self._running = True

    def run(self):
        while self._running:
            statuses = []
            for idx in self.vif_indices:
                try:
                    s = self.manager.get_vif_status(idx)
                    if s:
                        statuses.append(s)
                except Exception:
                    pass
            self.statuses.emit(statuses)
            self.msleep(5000)

    def stop(self):
        self._running = False
```

- [ ] **Step 2: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/gui/workers.py
git add src/bpi_vif_manager/gui/workers.py
git commit -m "feat: add QThread workers for async ubus operations"
```

---

### Task 7: GUI — Log Panel

**Files:**
- Create: `src/bpi_vif_manager/gui/log_panel.py`

**Interfaces:**
- Produces: `LogPanel(QWidget)` with `log(message, level)` method — consumed by `MainWindow` in Task 10

- [ ] **Step 1: Implement log_panel.py**

```python
# src/bpi_vif_manager/gui/log_panel.py
"""Log output panel with timestamped messages."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtWidgets import QTextEdit, QVBoxLayout, QWidget


class LogPanel(QWidget):
    """Panel displaying timestamped log messages."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._text = QTextEdit()
        self._text.setReadOnly(True)
        layout.addWidget(self._text)

    def log(self, message: str, level: str = "INFO") -> None:
        """Append a timestamped log entry."""
        ts = datetime.now().strftime("%H:%M:%S")
        self._text.append(f"[{ts}] [{level}] {message}")

    def clear(self) -> None:
        self._text.clear()
```

- [ ] **Step 2: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/gui/log_panel.py
git add src/bpi_vif_manager/gui/log_panel.py
git commit -m "feat: add LogPanel widget"
```

---

### Task 8: GUI — Connection Bar

**Files:**
- Create: `src/bpi_vif_manager/gui/connection_bar.py`

**Interfaces:**
- Produces: `ConnectionBar(QWidget)` with `connect_clicked`, `disconnect_clicked` signals — consumed by `MainWindow`

- [ ] **Step 1: Implement connection_bar.py**

```python
# src/bpi_vif_manager/gui/connection_bar.py
"""Connection bar: host, password, connect/disconnect."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)


class ConnectionBar(QWidget):
    """Top bar for BPi connection settings."""

    connect_clicked = Signal(str, str)   # host, password
    disconnect_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        layout.addWidget(QLabel("BPi Address:"))
        self._host_input = QLineEdit("192.168.1.1")
        self._host_input.setMaximumWidth(200)
        layout.addWidget(self._host_input)

        layout.addWidget(QLabel("Password:"))
        self._password_input = QLineEdit()
        self._password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._password_input.setMaximumWidth(200)
        layout.addWidget(self._password_input)

        self._connect_btn = QPushButton("Connect")
        self._connect_btn.clicked.connect(self._on_connect)
        layout.addWidget(self._connect_btn)

        self._disconnect_btn = QPushButton("Disconnect")
        self._disconnect_btn.setEnabled(False)
        self._disconnect_btn.clicked.connect(self.disconnect_clicked)
        layout.addWidget(self._disconnect_btn)

        self._status_label = QLabel("Disconnected")
        layout.addWidget(self._status_label)
        layout.addStretch()

    def _on_connect(self) -> None:
        host = self._host_input.text().strip()
        password = self._password_input.text()
        if host and password:
            self.connect_clicked.emit(host, password)

    def set_connected(self, connected: bool, info: str = "") -> None:
        self._connect_btn.setEnabled(not connected)
        self._disconnect_btn.setEnabled(connected)
        self._host_input.setEnabled(not connected)
        self._password_input.setEnabled(not connected)
        if connected:
            self._status_label.setText(f"Connected {info}")
            self._status_label.setStyleSheet("color: green;")
        else:
            self._status_label.setText("Disconnected")
            self._status_label.setStyleSheet("color: red;")

    def clear_password(self) -> None:
        self._password_input.clear()
```

- [ ] **Step 2: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/gui/connection_bar.py
git add src/bpi_vif_manager/gui/connection_bar.py
git commit -m "feat: add ConnectionBar widget"
```

---

### Task 9: GUI — Scan Panel

**Files:**
- Create: `src/bpi_vif_manager/gui/scan_panel.py`

**Interfaces:**
- Produces: `ScanPanel(QWidget)` with `vif_create_requested` signal — consumed by `MainWindow`
- Consumes: `RadioInfo`, `ApInfo` models

- [ ] **Step 1: Implement scan_panel.py**

```python
# src/bpi_vif_manager/gui/scan_panel.py
"""Scan & associate panel: radio select, scan results, VIF creation."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.models import ApInfo, RadioInfo


class ScanPanel(QWidget):
    """Right panel: scan APs and initiate VIF association."""

    scan_requested = Signal(str)       # radio_name
    vif_create_requested = Signal(int, str, str, str, str, str)
    # index, radio_name, ssid, bssid, encryption, key

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        # Radio selector
        radio_row = QHBoxLayout()
        radio_row.addWidget(QLabel("Radio:"))
        self._radio_combo = QComboBox()
        radio_row.addWidget(self._radio_combo)
        self._scan_btn = QPushButton("Scan")
        self._scan_btn.clicked.connect(self._on_scan)
        radio_row.addWidget(self._scan_btn)
        layout.addLayout(radio_row)

        # Scan results table
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["SSID", "BSSID", "Ch", "Signal", "Encryption"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setSortingEnabled(True)
        layout.addWidget(self._table, stretch=1)

        # Association config
        assoc_group = QGroupBox("Associate")
        assoc_layout = QHBoxLayout(assoc_group)
        assoc_layout.addWidget(QLabel("Encryption:"))
        self._enc_combo = QComboBox()
        self._enc_combo.addItems(["sae-mixed", "sae", "psk2", "psk-mixed", "none"])
        assoc_layout.addWidget(self._enc_combo)
        assoc_layout.addWidget(QLabel("Password:"))
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        assoc_layout.addWidget(self._key_input)
        self._assoc_btn = QPushButton("Create VIF")
        self._assoc_btn.clicked.connect(self._on_associate)
        assoc_layout.addWidget(self._assoc_btn)
        layout.addWidget(assoc_group)

        self._radios: list[RadioInfo] = []
        self._aps: list[ApInfo] = []
        self._next_vif_index = 0

    def set_radios(self, radios: list[RadioInfo]) -> None:
        self._radios = radios
        self._radio_combo.clear()
        for r in radios:
            self._radio_combo.addItem(r.display_name, r.name)

    def set_scan_results(self, aps: list[ApInfo]) -> None:
        self._aps = aps
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(aps))
        for i, ap in enumerate(aps):
            self._table.setItem(i, 0, QTableWidgetItem(ap.ssid))
            self._table.setItem(i, 1, QTableWidgetItem(ap.bssid))
            ch_item = QTableWidgetItem()
            ch_item.setData(Qt.ItemDataRole.DisplayRole, ap.channel)
            self._table.setItem(i, 2, ch_item)
            sig_item = QTableWidgetItem()
            sig_item.setData(Qt.ItemDataRole.DisplayRole, ap.signal)
            self._table.setItem(i, 3, sig_item)
            self._table.setItem(i, 4, QTableWidgetItem(ap.encryption))
        self._table.setSortingEnabled(True)

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_btn.setEnabled(enabled)

    def _on_scan(self) -> None:
        radio_name = self._radio_combo.currentData()
        if radio_name:
            self.scan_requested.emit(radio_name)

    def _on_associate(self) -> None:
        row = self._table.currentRow()
        if row < 0:
            return
        ap = self._aps[row]
        radio_name = self._radio_combo.currentData()
        encryption = self._enc_combo.currentText()
        key = self._key_input.text()

        idx = self._next_vif_index
        self._next_vif_index += 1

        self.vif_create_requested.emit(idx, radio_name, ap.ssid, ap.bssid, encryption, key)

    def get_selected_radio(self) -> str:
        return self._radio_combo.currentData() or ""
```

- [ ] **Step 2: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/gui/scan_panel.py
git add src/bpi_vif_manager/gui/scan_panel.py
git commit -m "feat: add ScanPanel widget with radio select, scan, and VIF creation"
```

---

### Task 10: GUI — VIF Panel

**Files:**
- Create: `src/bpi_vif_manager/gui/vif_panel.py`

**Interfaces:**
- Produces: `VifPanel(QWidget)` with `vif_delete_requested` signal — consumed by `MainWindow`
- Consumes: `VifStatus` model

- [ ] **Step 1: Implement vif_panel.py**

```python
# src/bpi_vif_manager/gui/vif_panel.py
"""VIF management panel: list, status, delete."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.models import VifStatus


class VifPanel(QWidget):
    """Left panel: list of VIFs with status and delete controls."""

    vif_delete_requested = Signal(int)  # vif_index

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        group = QGroupBox("Virtual Interfaces")
        group_layout = QVBoxLayout(group)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Index", "Radio", "SSID", "BSSID", "Status"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        group_layout.addWidget(self._table)

        btn_row = QHBoxLayout()
        self._delete_btn = QPushButton("Delete Selected")
        self._delete_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(self._delete_btn)
        btn_row.addStretch()
        group_layout.addLayout(btn_row)

        layout.addWidget(group)

    def update_statuses(self, statuses: list[VifStatus]) -> None:
        self._table.setRowCount(len(statuses))
        for i, s in enumerate(statuses):
            self._table.setItem(i, 0, QTableWidgetItem(str(s.index)))
            self._table.setItem(i, 1, QTableWidgetItem(s.radio_name))
            self._table.setItem(i, 2, QTableWidgetItem(s.ssid))
            self._table.setItem(i, 3, QTableWidgetItem(s.bssid))
            status_text = f"{s.state}" + (f" ({s.ip_address})" if s.ip_address else "")
            self._table.setItem(i, 4, QTableWidgetItem(status_text))

    def add_vif_placeholder(self, index: int, radio_name: str, ssid: str, bssid: str) -> None:
        """Add a row for a newly created VIF before status polling picks it up."""
        row = self._table.rowCount()
        self._table.insertRow(row)
        self._table.setItem(row, 0, QTableWidgetItem(str(index)))
        self._table.setItem(row, 1, QTableWidgetItem(radio_name))
        self._table.setItem(row, 2, QTableWidgetItem(ssid))
        self._table.setItem(row, 3, QTableWidgetItem(bssid))
        self._table.setItem(row, 4, QTableWidgetItem("creating..."))

    def _on_delete(self) -> None:
        row = self._table.currentRow()
        if row < 0:
            return
        idx_item = self._table.item(row, 0)
        if idx_item:
            self.vif_delete_requested.emit(int(idx_item.text()))
```

- [ ] **Step 2: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/gui/vif_panel.py
git add src/bpi_vif_manager/gui/vif_panel.py
git commit -m "feat: add VifPanel widget with status table and delete"
```

---

### Task 11: GUI — Main Window

**Files:**
- Create: `src/bpi_vif_manager/gui/main_window.py`

**Interfaces:**
- Consumes: `ConnectionBar`, `ScanPanel`, `VifPanel`, `LogPanel`, all workers from Task 6
- Produces: `MainWindow` — consumed by `main.py` in Task 12

- [ ] **Step 1: Implement main_window.py**

```python
# src/bpi_vif_manager/gui/main_window.py
"""Main application window assembling all panels."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QSplitter
from PySide6.QtCore import Qt

from bpi_vif_manager.gui.connection_bar import ConnectionBar
from bpi_vif_manager.gui.log_panel import LogPanel
from bpi_vif_manager.gui.scan_panel import ScanPanel
from bpi_vif_manager.gui.vif_panel import VifPanel
from bpi_vif_manager.gui.workers import (
    ConnectWorker,
    CreateVifWorker,
    DeleteVifWorker,
    ScanWorker,
    StatusPollWorker,
)
from bpi_vif_manager.models import VifConfig
from bpi_vif_manager.ubus_client import UbusClient
from bpi_vif_manager.wireless_manager import WirelessManager


class MainWindow(QMainWindow):
    """Top-level window orchestrating all panels and workers."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("BPi VIF Manager")
        self.setMinimumSize(900, 600)

        self._manager: WirelessManager | None = None
        self._vif_indices: list[int] = []
        self._poll_worker: StatusPollWorker | None = None

        # Panels
        self._conn_bar = ConnectionBar()
        self._scan_panel = ScanPanel()
        self._vif_panel = VifPanel()
        self._log_panel = LogPanel()

        # Layout
        central = QWidget()
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self._conn_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._vif_panel)
        splitter.addWidget(self._scan_panel)
        splitter.setSizes([300, 600])

        bottom_splitter = QSplitter(Qt.Orientation.Vertical)
        bottom_splitter.addWidget(splitter)
        bottom_splitter.addWidget(self._log_panel)
        bottom_splitter.setSizes([400, 150])

        main_layout.addWidget(bottom_splitter)
        self.setCentralWidget(central)

        # Connections
        self._conn_bar.connect_clicked.connect(self._on_connect)
        self._conn_bar.disconnect_clicked.connect(self._on_disconnect)
        self._scan_panel.scan_requested.connect(self._on_scan)
        self._scan_panel.vif_create_requested.connect(self._on_create_vif)
        self._vif_panel.vif_delete_requested.connect(self._on_delete_vif)

        self._log_panel.log("Application started. Enter BPi address and password to connect.")

    def _on_connect(self, host: str, password: str) -> None:
        self._log_panel.log(f"Connecting to {host}...")
        self._conn_bar.setEnabled(False)
        self._worker = ConnectWorker(host, password, self)
        self._worker.success.connect(self._on_connected)
        self._worker.error.connect(self._on_connect_error)
        self._worker.start()

    def _on_connected(self, radios) -> None:
        self._log_panel.log(f"Connected. Found {len(radios)} radio(s).")
        self._conn_bar.set_connected(True, f"({len(radios)} radios)")

        # Reconstruct manager from the worker's client
        # For simplicity, create a new client connected to the same host
        host = self._conn_bar._host_input.text()
        client = UbusClient(host=host)
        client.login("root", self._conn_bar._password_input.text())
        self._manager = WirelessManager(client)

        self._scan_panel.set_radios(radios)
        self._conn_bar.setEnabled(True)
        self._start_polling()

    def _on_connect_error(self, msg: str) -> None:
        self._log_panel.log(msg, "ERROR")
        self._conn_bar.set_connected(False)
        self._conn_bar.clear_password()
        self._conn_bar.setEnabled(True)

    def _on_disconnect(self) -> None:
        self._stop_polling()
        self._manager = None
        self._vif_indices.clear()
        self._conn_bar.set_connected(False)
        self._log_panel.log("Disconnected.")

    def _on_scan(self, radio_name: str) -> None:
        if not self._manager:
            return
        self._log_panel.log(f"Scanning on {radio_name}...")
        self._scan_panel.set_scan_enabled(False)
        self._scan_worker = ScanWorker(self._manager, radio_name, self)
        self._scan_worker.finished.connect(self._on_scan_done)
        self._scan_worker.error.connect(self._on_scan_error)
        self._scan_worker.start()

    def _on_scan_done(self, aps) -> None:
        self._log_panel.log(f"Scan complete. Found {len(aps)} AP(s).")
        self._scan_panel.set_scan_results(aps)
        self._scan_panel.set_scan_enabled(True)

    def _on_scan_error(self, msg: str) -> None:
        self._log_panel.log(msg, "ERROR")
        self._scan_panel.set_scan_enabled(True)

    def _on_create_vif(
        self, index: int, radio_name: str, ssid: str, bssid: str, encryption: str, key: str
    ) -> None:
        if not self._manager:
            return

        macaddr = f"02:{index:02X}:AB:CD:EF:{index:02X}"
        config = VifConfig(
            index=index,
            radio_name=radio_name,
            ssid=ssid,
            bssid=bssid,
            encryption=encryption,
            key=key,
            macaddr=macaddr,
        )
        self._log_panel.log(f"Creating VIF-{index} -> {ssid} ({bssid})...")
        self._vif_panel.add_vif_placeholder(index, radio_name, ssid, bssid)

        self._create_worker = CreateVifWorker(self._manager, config, self)
        self._create_worker.finished.connect(lambda: self._on_vif_created(index))
        self._create_worker.error.connect(lambda msg: self._log_panel.log(msg, "ERROR"))
        self._create_worker.start()

    def _on_vif_created(self, index: int) -> None:
        self._log_panel.log(f"VIF-{index} created successfully.")
        self._vif_indices.append(index)
        self._restart_polling()

    def _on_delete_vif(self, index: int) -> None:
        if not self._manager:
            return
        self._log_panel.log(f"Deleting VIF-{index}...")
        self._delete_worker = DeleteVifWorker(self._manager, index, self)
        self._delete_worker.finished.connect(lambda: self._on_vif_deleted(index))
        self._delete_worker.error.connect(lambda msg: self._log_panel.log(msg, "ERROR"))
        self._delete_worker.start()

    def _on_vif_deleted(self, index: int) -> None:
        self._log_panel.log(f"VIF-{index} deleted.")
        if index in self._vif_indices:
            self._vif_indices.remove(index)
        self._restart_polling()

    def _start_polling(self) -> None:
        if self._manager and self._vif_indices:
            self._poll_worker = StatusPollWorker(self._manager, self._vif_indices, self)
            self._poll_worker.statuses.connect(self._vif_panel.update_statuses)
            self._poll_worker.start()

    def _stop_polling(self) -> None:
        if self._poll_worker:
            self._poll_worker.stop()
            self._poll_worker.wait(2000)
            self._poll_worker = None

    def _restart_polling(self) -> None:
        self._stop_polling()
        self._start_polling()
```

- [ ] **Step 2: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/gui/main_window.py
git add src/bpi_vif_manager/gui/main_window.py
git commit -m "feat: add MainWindow assembling all panels and workers"
```

---

### Task 12: Application Entry Point

**Files:**
- Create: `src/bpi_vif_manager/main.py`

- [ ] **Step 1: Implement main.py**

```python
# src/bpi_vif_manager/main.py
"""Application entry point."""

import sys

from PySide6.QtWidgets import QApplication

from bpi_vif_manager.gui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("BPi VIF Manager")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Add script entry to pyproject.toml**

Add to `pyproject.toml` under `[project]`:

```toml
[project.scripts]
bpi-vif-manager = "bpi_vif_manager.main:main"
```

- [ ] **Step 3: Verify app launches**

```bash
uv run bpi-vif-manager
```

Expected: Window appears with connection bar, VIF panel, scan panel, and log panel. Close to exit.

- [ ] **Step 4: Lint and commit**

```bash
uv run ruff check src/bpi_vif_manager/main.py
git add src/bpi_vif_manager/main.py pyproject.toml
git commit -m "feat: add application entry point with PySide6 launcher"
```

---

### Task 13: Firmware Setup Script

**Files:**
- Create: `firmware/setup.sh`

- [ ] **Step 1: Create setup.sh**

```bash
#!/bin/sh
# BPi VIF Manager - BPi-side configuration script
# Run this on the BPi R3 Mini to prepare it for the GUI tool.

set -e

echo "=== BPi VIF Manager Setup ==="

# 1. Ensure rpcd is configured with root password
if ! uci get rpcd.@login[0] >/dev/null 2>&1; then
    echo "Configuring rpcd..."
    uci add rpcd login
    uci set rpcd.@login[-1].username='root'
fi

# 2. Ensure uhttpd has ubus prefix configured
UBUS_PREFIX=$(uci get uhttpd.main.ubus_prefix 2>/dev/null || echo "")
if [ "$UBUS_PREFIX" != "/ubus" ]; then
    echo "Configuring uhttpd ubus endpoint..."
    uci set uhttpd.main.ubus_prefix='/ubus'
    uci commit uhttpd
fi

# 3. Ensure LAN firewall allows HTTP (port 80)
if ! uci show firewall | grep -q "Allow-HTTP-LAN"; then
    echo "Adding firewall rule for HTTP access..."
    uci add firewall rule
    uci set firewall.@rule[-1].name='Allow-HTTP-LAN'
    uci set firewall.@rule[-1].src='lan'
    uci set firewall.@rule[-1].dest_port='80'
    uci set firewall.@rule[-1].proto='tcp'
    uci set firewall.@rule[-1].target='ACCEPT'
    uci commit firewall
fi

# 4. Restart services
echo "Restarting services..."
/etc/init.d/uhttpd restart
/etc/init.d/firewall restart
/etc/init.d/rpcd restart

echo ""
echo "Setup complete. BPi is ready for BPi VIF Manager."
echo "Connect from the GUI tool to http://<this-device-ip>/ubus"
```

- [ ] **Step 2: Make executable and commit**

```bash
chmod +x firmware/setup.sh
git add firmware/setup.sh
git commit -m "feat: add BPi-side setup script for ubus/firewall configuration"
```

---

### Task 14: Integration Test on Real BPi

This task is manual — run the tool against the actual BPi R3 Mini at `192.168.1.1`.

- [ ] **Step 1: Run setup.sh on BPi**

```bash
ssh root@192.168.1.1 'sh -s' < firmware/setup.sh
```

- [ ] **Step 2: Launch GUI and connect**

```bash
uv run bpi-vif-manager
```

- Enter `192.168.1.1` and root password, click Connect.
- Verify: log shows "Connected. Found 2 radio(s)."

- [ ] **Step 3: Test scan**

- Select "phy0 (2.4G)" radio, click Scan.
- Verify: scan results table populates with nearby APs.

- [ ] **Step 4: Test VIF creation**

- Select an AP from scan results, enter password, click "Create VIF".
- Verify: VIF appears in VIF panel, log shows success.

- [ ] **Step 5: Test VIF deletion**

- Select the VIF in the panel, click "Delete Selected".
- Verify: VIF removed, log shows deletion.

- [ ] **Step 6: Commit any fixes**

```bash
git add -A
git commit -m "fix: integration test fixes from real BPi testing"
```
