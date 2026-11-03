# Simulation Module + Reusability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add business traffic simulation for VIFs (HTTP/Ping/DNS/IPTV) and improve cross-device reusability.

**Architecture:** Traffic generation runs on BPi via SSH commands (`curl`, `ping`, `nslookup`, `igmpproxy`). Policy routing binds each VIF's traffic to its interface. GUI adds a new "Simulation" tab for configuration and monitoring.

**Tech Stack:** Python 3.10+, PySide6, SSH (subprocess), curl/ping/nslookup on BPi

**Spec:** `docs/superpowers/specs/2026-09-26-simulation-module-design.md`

## Global Constraints

- All hardware config via auto-detect or soft config
- Traffic commands executed via SSH (`subprocess.run(["ssh", ...])`)
- SSH username configurable (default `root`)
- `max_stas` dynamically detected from `iw list`
- Fan control hidden if PWM hardware not detected
- Every commit must pass `ruff check` and `ruff format --check`

---

## File Structure

```
src/bpi_vif_manager/
├── simulation/
│   ├── __init__.py
│   ├── config.py           # SimulationConfig dataclass
│   ├── traffic_gen.py      # TrafficGenerator: SSH-based traffic control
│   └── igmp_config.py      # IgmpManager: igmpproxy config
├── gui/
│   ├── simulation_panel.py # SimulationPanel widget
│   ├── system_panel.py     # MODIFY: conditional fan control
│   ├── connection_bar.py   # MODIFY: add username field
│   ├── i18n.py             # MODIFY: add simulation i18n keys
│   └── main_window.py      # MODIFY: add simulation tab + worker
├── wireless_manager.py     # MODIFY: get_max_stas(), policy routing, install_deps()
├── models.py               # MODIFY: add SimulationStatus
└── workers.py              # MODIFY: add SimulationWorker
tests/
├── test_simulation_config.py
└── test_traffic_gen.py
```

---

### Task 1: SSH Username Configurable

**Files:**
- Modify: `src/bpi_vif_manager/gui/connection_bar.py`
- Modify: `src/bpi_vif_manager/gui/workers.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`

**Interfaces:**
- Produces: `ConnectionBar.get_username() -> str`, `ConnectWorker(host, username, password)`
- Consumed by: `MainWindow._on_connect()`

- [ ] **Step 1: Add username field to ConnectionBar**

In `connection_bar.py`, add a username QLineEdit between host and password:

```python
# After host input, before password:
layout.addWidget(QLabel(tr("username")))
self._username_input = QLineEdit("root")
self._username_input.setMaximumWidth(120)
layout.addWidget(self._username_input)
```

Add getter:
```python
def get_username(self) -> str:
    return self._username_input.text().strip() or "root"
```

Add to `retranslate_ui`:
```python
# Update username label text
```

- [ ] **Step 2: Update ConnectWorker to accept username**

In `workers.py`, change `ConnectWorker.__init__` to accept `username` parameter and use it in `client.login()`.

- [ ] **Step 3: Update MainWindow._on_connect**

Pass username from `self._conn_bar.get_username()` to `ConnectWorker`.

- [ ] **Step 4: Add i18n key**

```python
"username": {"en": "Username:", "zh": "用户名:"},
```

- [ ] **Step 5: Lint, test, commit**

```bash
~/.local/bin/uv run ruff format src/ && ~/.local/bin/uv run ruff check src/
git add -A && git commit -m "feat: add configurable SSH username to connection bar"
```

---

### Task 2: Dynamic max_stas Detection

**Files:**
- Modify: `src/bpi_vif_manager/wireless_manager.py`
- Modify: `src/bpi_vif_manager/gui/scan_panel.py`

**Interfaces:**
- Produces: `WirelessManager.get_max_stas() -> int`
- Consumed by: `MainWindow._on_scan()`, `MainWindow._on_create_vif()`, `ScanPanel.set_max_stas()`

- [ ] **Step 1: Implement get_max_stas() in WirelessManager**

```python
def get_max_stas(self) -> int:
    """Detect max STA interfaces from iw list."""
    import subprocess
    try:
        out = subprocess.check_output(
            ["ssh", "-o", "StrictHostKeyChecking=no",
             "-o", "ConnectTimeout=5",
             f"root@{self._client.host}",
             "iw list 2>/dev/null | grep -A1 'valid interface combinations'"],
            timeout=10, text=True,
        )
        import re
        match = re.search(r'#\{ managed \} <= (\d+)', out)
        if match:
            return int(match.group(1))
    except Exception:
        pass
    return 19  # fallback default
```

- [ ] **Step 2: Update ScanPanel to accept dynamic max**

Add `set_max_stas(max_val: int)` method that updates `self._count_spin.setMaximum(max_val)`.

- [ ] **Step 3: Update MainWindow to use dynamic max**

In `_on_connected`, call `manager.get_max_stas()` and pass to `self._scan_panel.set_max_stas()`. Store value for use in `_on_scan` and `_on_create_vif`.

- [ ] **Step 4: Remove hardcoded 19 from WirelessManager.max_stas_per_radio()**

Change to call `get_max_stas()` dynamically, or store the value from connection.

- [ ] **Step 5: Lint, test, commit**

```bash
~/.local/bin/uv run ruff check src/
git add -A && git commit -m "feat: detect max STA limit dynamically from iw list"
```

---

### Task 3: Conditional Fan Control in SystemPanel

**Files:**
- Modify: `src/bpi_vif_manager/gui/system_panel.py`
- Modify: `src/bpi_vif_manager/wireless_manager.py`

**Interfaces:**
- Produces: `WirelessManager.has_fan_hardware() -> bool`
- Consumed by: `SystemPanel.set_fan_visible(visible: bool)`

- [ ] **Step 1: Add has_fan_hardware() to WirelessManager**

```python
def has_fan_hardware(self) -> bool:
    """Check if PWM fan hardware exists."""
    import subprocess
    try:
        subprocess.check_output(
            ["ssh", "-o", "StrictHostKeyChecking=no",
             "-o", "ConnectTimeout=5",
             f"root@{self._client.host}",
             "test -f /sys/class/hwmon/hwmon1/pwm1_enable"],
            timeout=10,
        )
        return True
    except Exception:
        return False
```

- [ ] **Step 2: Add set_fan_visible() to SystemPanel**

```python
def set_fan_visible(self, visible: bool) -> None:
    self._fan_group.setVisible(visible)
```

- [ ] **Step 3: Call from MainWindow._on_connected**

```python
self._system_panel.set_fan_visible(self._manager.has_fan_hardware())
```

- [ ] **Step 4: Lint, commit**

```bash
git add -A && git commit -m "feat: hide fan control when PWM hardware not detected"
```

---

### Task 4: Simulation Data Models

**Files:**
- Create: `src/bpi_vif_manager/simulation/__init__.py`
- Create: `src/bpi_vif_manager/simulation/config.py`
- Create: `tests/test_simulation_config.py`

**Interfaces:**
- Produces: `SimulationConfig` dataclass, `SimulationStatus` dataclass

- [ ] **Step 1: Write tests**

```python
# tests/test_simulation_config.py
from bpi_vif_manager.simulation.config import SimulationConfig, SimulationStatus

def test_simulation_config_defaults():
    cfg = SimulationConfig(http_server="192.168.1.100:8080")
    assert cfg.dns_server == "8.8.8.8"
    assert cfg.duration_minutes == 10
    assert cfg.bandwidth_mbps == 1.0
    assert cfg.enable_http is True
    assert cfg.enable_ping is False
    assert cfg.enable_dns is False
    assert cfg.enable_iptv is False

def test_simulation_status():
    status = SimulationStatus(vif_index=0, iface="phy1-sta0", ip="192.168.31.33")
    assert status.vif_index == 0
    assert status.rx_bytes == 0
    assert status.tx_bytes == 0
```

- [ ] **Step 2: Implement config.py**

```python
# src/bpi_vif_manager/simulation/config.py
from dataclasses import dataclass, field

@dataclass
class SimulationConfig:
    http_server: str
    dns_server: str = "8.8.8.8"
    duration_minutes: int = 10
    bandwidth_mbps: float = 1.0
    enable_http: bool = True
    enable_ping: bool = False
    enable_dns: bool = False
    enable_iptv: bool = False
    iptv_group: str = "239.1.1.1"
    ping_target: str = ""

@dataclass
class SimulationStatus:
    vif_index: int
    iface: str
    ip: str
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_rate: float = 0.0  # bytes/s
    tx_rate: float = 0.0
    active_types: list[str] = field(default_factory=list)
```

- [ ] **Step 3: Run tests, lint, commit**

```bash
~/.local/bin/uv run pytest tests/test_simulation_config.py -v
git add -A && git commit -m "feat: add SimulationConfig and SimulationStatus models"
```

---

### Task 5: Traffic Generator — SSH Command Layer

**Files:**
- Create: `src/bpi_vif_manager/simulation/traffic_gen.py`
- Create: `tests/test_traffic_gen.py`

**Interfaces:**
- Produces: `TrafficGenerator` class with `start_vif_traffic()`, `stop_all_traffic()`, `get_traffic_stats()`
- Consumes: `SimulationConfig`, `UbusClient.host`

- [ ] **Step 1: Write tests**

```python
# tests/test_traffic_gen.py
from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator
from bpi_vif_manager.simulation.config import SimulationConfig

def test_build_http_command():
    gen = TrafficGenerator("192.168.1.1")
    cmd = gen._build_http_cmd("phy1-sta0", "192.168.31.100:8080", 1.0)
    assert "curl" in cmd
    assert "phy1-sta0" in cmd
    assert "limit-rate" in cmd

def test_build_ping_command():
    gen = TrafficGenerator("192.168.1.1")
    cmd = gen._build_ping_cmd("phy1-sta0", "8.8.8.8")
    assert "ping" in cmd
    assert "phy1-sta0" in cmd

def test_build_dns_command():
    gen = TrafficGenerator("192.168.1.1")
    cmd = gen._build_dns_cmd("8.8.8.8")
    assert "nslookup" in cmd
```

- [ ] **Step 2: Implement traffic_gen.py**

Key methods:
- `_ssh_exec(cmd: str) -> str`: Execute command via SSH
- `_build_http_cmd(iface, server, bandwidth_mbps) -> str`
- `_build_ping_cmd(iface, target) -> str`
- `_build_dns_cmd(dns_server) -> str`
- `_setup_policy_routing(iface_ip: str, gateway: str, iface: str) -> None`
- `_cleanup_policy_routing(iface_ip: str) -> None`
- `start_vif_traffic(vif_index, iface, ip, gateway, config: SimulationConfig) -> None`
- `stop_all_traffic() -> None`
- `get_traffic_stats(iface: str) -> dict`

Traffic commands:
```python
# HTTP
f"curl --interface {iface} --limit-rate {int(bw_mbps)}M -o /dev/null -s http://{server}/ &"

# Ping
f"ping -I {iface} -i 1 {target} &"

# DNS loop
f"while true; do nslookup google.com {dns_server} >/dev/null 2>&1; sleep 5; done &"
```

- [ ] **Step 3: Run tests, lint, commit**

```bash
~/.local/bin/uv run pytest tests/test_traffic_gen.py -v
git add -A && git commit -m "feat: add TrafficGenerator with HTTP/Ping/DNS traffic commands"
```

---

### Task 6: IGMP Proxy Configuration

**Files:**
- Create: `src/bpi_vif_manager/simulation/igmp_config.py`

**Interfaces:**
- Produces: `IgmpManager` with `install()`, `configure(ifaces)`, `start()`, `stop()`

- [ ] **Step 1: Implement igmp_config.py**

```python
class IgmpManager:
    def __init__(self, host: str):
        self._host = host

    def _ssh_exec(self, cmd: str) -> bool:
        # SSH exec helper
        ...

    def install(self) -> bool:
        """Install igmpproxy via apk."""
        return self._ssh_exec("apk add igmpproxy")

    def configure(self, upstream: str, downstream_ifaces: list[str]) -> bool:
        """Write /etc/igmpproxy.conf."""
        conf = f"quickleave\nphyint {upstream} upstream\naltnet 0.0.0.0/0\n"
        for iface in downstream_ifaces:
            conf += f"phyint {iface} downstream\n"
        return self._ssh_exec(f"echo '{conf}' > /etc/igmpproxy.conf")

    def start(self) -> bool:
        return self._ssh_exec("igmpproxy &")

    def stop(self) -> bool:
        return self._ssh_exec("killall igmpproxy 2>/dev/null")
```

- [ ] **Step 2: Commit**

```bash
git add -A && git commit -m "feat: add IgmpManager for IPTV multicast proxy config"
```

---

### Task 7: Simulation Panel GUI

**Files:**
- Create: `src/bpi_vif_manager/gui/simulation_panel.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`

**Interfaces:**
- Produces: `SimulationPanel` with `start_requested`, `stop_requested` signals
- Consumes: `SimulationConfig`

- [ ] **Step 1: Add i18n keys for simulation**

```python
"tab_simulation": {"en": "Simulation", "zh": "业务仿真"},
"sim_config": {"en": "Simulation Config", "zh": "仿真配置"},
"sim_http_server": {"en": "HTTP Server", "zh": "HTTP 服务器"},
"sim_dns_server": {"en": "DNS Server", "zh": "DNS 服务器"},
"sim_duration": {"en": "Duration (min)", "zh": "时长 (分钟)"},
"sim_bandwidth": {"en": "Bandwidth (Mbps/VIF)", "zh": "带宽 (Mbps/VIF)"},
"sim_traffic_types": {"en": "Traffic Types", "zh": "流量类型"},
"sim_iptv_group": {"en": "IPTV Group", "zh": "IPTV 组播组"},
"sim_ping_target": {"en": "Ping Target", "zh": "Ping 目标"},
"sim_start": {"en": "Start Simulation", "zh": "开始仿真"},
"sim_stop": {"en": "Stop Simulation", "zh": "停止仿真"},
"sim_status": {"en": "Simulation Status", "zh": "仿真状态"},
"sim_col_vif": {"en": "VIF", "zh": "VIF"},
"sim_col_iface": {"en": "Interface", "zh": "接口"},
"sim_col_ip": {"en": "IP", "zh": "IP"},
"sim_col_rx_rate": {"en": "RX Rate", "zh": "接收速率"},
"sim_col_tx_rate": {"en": "TX Rate", "zh": "发送速率"},
"sim_col_types": {"en": "Active", "zh": "活跃流量"},
```

- [ ] **Step 2: Implement simulation_panel.py**

Layout:
- Top: config inputs (http_server, dns_server, duration, bandwidth)
- Middle: checkboxes (HTTP, Ping, DNS, IPTV) + IPTV group + ping target
- Buttons: Start / Stop
- Bottom: status table (VIF, Interface, IP, RX Rate, TX Rate, Active Types)

Signals:
- `start_requested = Signal(object)` — emits SimulationConfig
- `stop_requested = Signal()`

Methods:
- `get_config() -> SimulationConfig`
- `update_statuses(statuses: list[SimulationStatus])`
- `set_running(running: bool)` — enable/disable inputs

- [ ] **Step 3: Lint, commit**

```bash
git add -A && git commit -m "feat: add SimulationPanel GUI with config and status display"
```

---

### Task 8: Simulation Worker

**Files:**
- Modify: `src/bpi_vif_manager/gui/workers.py`

**Interfaces:**
- Produces: `SimulationWorker` with `log`, `status_update`, `completed` signals

- [ ] **Step 1: Implement SimulationWorker**

```python
class SimulationWorker(QThread):
    log = Signal(str, str)
    status_update = Signal(list)  # list[SimulationStatus]
    completed = Signal()

    def __init__(self, traffic_gen, config, vif_list, parent=None):
        # vif_list: list of (index, iface, ip, gateway)

    def run(self):
        # 1. Install deps (curl, igmpproxy) if needed
        # 2. For each VIF: setup policy routing + start traffic
        # 3. Poll traffic stats every 5s
        # 4. Wait for duration or cancellation
        # 5. Stop all traffic + cleanup

    def cancel(self):
        self._cancelled = True
```

- [ ] **Step 2: Commit**

```bash
git add -A && git commit -m "feat: add SimulationWorker for async traffic generation"
```

---

### Task 9: Policy Routing in WirelessManager

**Files:**
- Modify: `src/bpi_vif_manager/wireless_manager.py`

**Interfaces:**
- Produces: `WirelessManager.setup_policy_routing()`, `cleanup_policy_routing()`, `install_simulation_deps()`

- [ ] **Step 1: Add policy routing methods**

```python
def setup_policy_routing(self, vif_ip: str, gateway: str, vif_iface: str, table_id: int) -> bool:
    """Add source-based routing rule for a VIF."""
    cmd = (
        f"ip rule add from {vif_ip} table {table_id} && "
        f"ip route add default via {gateway} dev {vif_iface} table {table_id}"
    )
    return self._ssh_exec(cmd)

def cleanup_policy_routing(self, vif_ip: str, table_id: int) -> bool:
    """Remove source-based routing rule for a VIF."""
    cmd = f"ip rule del from {vif_ip} table {table_id} 2>/dev/null; ip route flush table {table_id}"
    return self._ssh_exec(cmd)

def install_simulation_deps(self) -> bool:
    """Install curl and igmpproxy on BPi."""
    return self._ssh_exec("apk update && apk add curl igmpproxy")
```

- [ ] **Step 2: Commit**

```bash
git add -A && git commit -m "feat: add policy routing and simulation dependency installation"
```

---

### Task 10: MainWindow Integration

**Files:**
- Modify: `src/bpi_vif_manager/gui/main_window.py`

- [ ] **Step 1: Add SimulationPanel as Tab 3**

```python
from bpi_vif_manager.gui.simulation_panel import SimulationPanel
# In __init__:
self._sim_panel = SimulationPanel()
self._tabs.addTab(self._sim_panel, tr("tab_simulation"))
```

- [ ] **Step 2: Connect signals**

```python
self._sim_panel.start_requested.connect(self._on_start_simulation)
self._sim_panel.stop_requested.connect(self._on_stop_simulation)
```

- [ ] **Step 3: Implement simulation handlers**

```python
def _on_start_simulation(self, config):
    # Build vif_list from self._vif_indices + interface statuses
    # Create TrafficGenerator + SimulationWorker
    # Start worker

def _on_stop_simulation(self):
    # Cancel worker
    # Stop all traffic on BPi
```

- [ ] **Step 4: Update _on_language_changed**

Add `self._sim_panel.retranslate_ui()` and `self._tabs.setTabText(3, tr("tab_simulation"))`.

- [ ] **Step 5: Lint, test, commit**

```bash
~/.local/bin/uv run ruff format src/ && ~/.local/bin/uv run ruff check src/
~/.local/bin/uv run pytest tests/ -q
git add -A && git commit -m "feat: integrate simulation panel into main window"
```

---

### Task 11: Traffic Stats Monitoring

**Files:**
- Modify: `src/bpi_vif_manager/simulation/traffic_gen.py`

- [ ] **Step 1: Implement get_traffic_stats()**

```python
def get_traffic_stats(self, iface: str) -> dict:
    """Read /proc/net/dev for interface traffic counters."""
    out = self._ssh_exec(f"cat /proc/net/dev | grep {iface}")
    # Parse: iface: rx_bytes rx_packets ... tx_bytes tx_packets ...
    # Return {"rx_bytes": N, "tx_bytes": N}
```

- [ ] **Step 2: Update SimulationWorker to poll stats**

In `SimulationWorker.run()`, after starting traffic:
```python
while elapsed < duration_s and not self._cancelled:
    statuses = []
    for vif in vif_list:
        stats = traffic_gen.get_traffic_stats(vif.iface)
        statuses.append(SimulationStatus(..., rx_bytes=stats["rx_bytes"], ...))
    self.status_update.emit(statuses)
    self.msleep(5000)
```

- [ ] **Step 3: Commit**

```bash
git add -A && git commit -m "feat: add traffic stats monitoring via /proc/net/dev"
```

---

### Task 12: Integration Test on Real BPi

Manual testing on real hardware.

- [ ] **Step 1: Install deps on BPi**

```bash
ssh root@192.168.1.1 "apk update && apk add curl igmpproxy"
```

- [ ] **Step 2: Launch GUI, connect, create VIFs**

- [ ] **Step 3: Configure simulation (HTTP server, bandwidth, duration)**

- [ ] **Step 4: Start simulation, verify traffic flows**

- [ ] **Step 5: Check stats display in GUI**

- [ ] **Step 6: Stop simulation, verify cleanup**

- [ ] **Step 7: Commit any fixes**

```bash
git add -A && git commit -m "fix: integration test fixes"
```
