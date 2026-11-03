# Simulation Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor the business simulation from user-configured server targets to built-in real-world Chinese internet traffic (web browsing, file download, DNS, ping) with per-request success/failure tracking.

**Architecture:** Each simulation type runs as a Python loop that dispatches individual SSH commands to the BPi, parses results, and updates per-VIF counters. Policy routing is set up per-VIF to route traffic through the correct wireless interface. Built-in URL/target lists eliminate user configuration.

**Tech Stack:** PySide6 (Qt6), SSH subprocess, curl/nslookup/ping on OpenWrt

**Spec:** `docs/superpowers/specs/2026-09-19-simulation-refactor-design.md`

## Global Constraints

- Python 3.10+, PySide6 >= 6.6
- All SSH commands use `StrictHostKeyChecking=no`, `ConnectTimeout=5`
- Policy routing: `ip rule from <vif_ip> table <table_id>` + `ip route default via <gateway> dev <iface> table <table_id>`
- Ping must use `-I <source_ip>` (not `-I <iface_name>`)
- curl must use `--interface <iface>` and `-L` (follow redirects)
- Process naming prefix: `bpi_sim_` (for `pkill -f bpi_sim_` cleanup)

---

### Task 1: Data Models

**Files:**
- Modify: `src/bpi_vif_manager/simulation/config.py`
- Modify: `tests/test_simulation_config.py`

**Interfaces:**
- Produces: `SimulationConfig`, `SimulationResult`, `SimulationStatus` — consumed by Tasks 2, 3, 4

- [ ] **Step 1: Write tests for SimulationResult**

```python
# tests/test_simulation_config.py — add these tests

def test_simulation_result_default():
    from bpi_vif_manager.simulation.config import SimulationResult
    r = SimulationResult()
    assert r.attempts == 0
    assert r.successes == 0
    assert r.failures == 0
    assert r.success_rate == 0.0
    assert r.display == "—"

def test_simulation_result_display():
    from bpi_vif_manager.simulation.config import SimulationResult
    r = SimulationResult(attempts=15, successes=12, failures=3)
    assert r.success_rate == 80.0
    assert r.display == "12/15 (80%)"

def test_simulation_result_all_fail():
    from bpi_vif_manager.simulation.config import SimulationResult
    r = SimulationResult(attempts=5, successes=0, failures=5)
    assert r.success_rate == 0.0
    assert r.display == "0/5 (0%)"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/test_simulation_config.py -v`
Expected: FAIL — `ImportError: cannot import name 'SimulationResult'`

- [ ] **Step 3: Implement SimulationResult**

Add to `src/bpi_vif_manager/simulation/config.py`:

```python
@dataclass
class SimulationResult:
    """Aggregated success/failure counters for one simulation type on one VIF."""

    attempts: int = 0
    successes: int = 0
    failures: int = 0

    @property
    def success_rate(self) -> float:
        return (self.successes / self.attempts * 100) if self.attempts > 0 else 0.0

    @property
    def display(self) -> str:
        if self.attempts == 0:
            return "—"
        return f"{self.successes}/{self.attempts} ({self.success_rate:.0f}%)"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/test_simulation_config.py -v`
Expected: PASS

- [ ] **Step 5: Write tests for revised SimulationConfig**

```python
def test_simulation_config_defaults():
    from bpi_vif_manager.simulation.config import SimulationConfig
    c = SimulationConfig()
    assert c.duration_minutes == 10
    assert c.enable_web is True
    assert c.enable_download is False
    assert c.download_rate_mbps == 5.0
    assert c.enable_dns is False
    assert c.dns_server == "223.5.5.5"
    assert c.enable_ping is False
    assert c.ping_target == "223.5.5.5"
    assert c.web_interval_sec == 10
    assert c.download_interval_sec == 5
    assert c.dns_interval_sec == 5
    assert c.ping_interval_sec == 1

def test_simulation_config_custom():
    from bpi_vif_manager.simulation.config import SimulationConfig
    c = SimulationConfig(
        duration_minutes=30,
        enable_web=True,
        enable_download=True,
        download_rate_mbps=10.0,
        enable_dns=True,
        dns_server="119.29.29.29",
        enable_ping=True,
        ping_target="qq.com",
    )
    assert c.duration_minutes == 30
    assert c.download_rate_mbps == 10.0
    assert c.dns_server == "119.29.29.29"
    assert c.ping_target == "qq.com"
```

- [ ] **Step 6: Replace SimulationConfig**

Replace the existing `SimulationConfig` in `config.py`:

```python
@dataclass
class SimulationConfig:
    """Configuration for traffic simulation."""

    duration_minutes: int = 10
    enable_web: bool = True
    enable_download: bool = False
    download_rate_mbps: float = 5.0
    enable_dns: bool = False
    dns_server: str = "223.5.5.5"
    enable_ping: bool = False
    ping_target: str = "223.5.5.5"
    web_interval_sec: int = 10
    download_interval_sec: int = 5
    dns_interval_sec: int = 5
    ping_interval_sec: int = 1
```

Remove the old validation (`__post_init__`, `_IP_PORT_RE`, `_IP_RE`, `_is_valid_ip`, `_is_multicast`) since no user input needs shell-injection validation — all targets are built-in.

- [ ] **Step 7: Update SimulationStatus**

Replace the existing `SimulationStatus`:

```python
@dataclass
class SimulationStatus:
    """Runtime status of a single VIF during simulation."""

    vif_index: int
    iface: str
    ip: str
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_rate: float = 0.0
    tx_rate: float = 0.0
    active_types: list[str] = field(default_factory=list)
    web_result: SimulationResult = field(default_factory=SimulationResult)
    download_result: SimulationResult = field(default_factory=SimulationResult)
    dns_result: SimulationResult = field(default_factory=SimulationResult)
    ping_result: SimulationResult = field(default_factory=SimulationResult)
```

- [ ] **Step 8: Run all config tests**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/test_simulation_config.py -v`
Expected: ALL PASS

- [ ] **Step 9: Commit**

```bash
git add src/bpi_vif_manager/simulation/config.py tests/test_simulation_config.py
git commit -m "refactor: rewrite simulation config models with result tracking"
```

---

### Task 2: Traffic Generator

**Files:**
- Modify: `src/bpi_vif_manager/simulation/traffic_gen.py`
- Modify: `tests/test_traffic_gen.py`

**Interfaces:**
- Consumes: `SimulationConfig` (from Task 1)
- Produces: `TrafficGenerator` methods — consumed by Task 4 (SimulationWorker)

- [ ] **Step 1: Write tests for URL/target lists**

```python
# tests/test_traffic_gen.py — replace existing tests

def test_web_urls_not_empty():
    from bpi_vif_manager.simulation.traffic_gen import WEB_URLS
    assert len(WEB_URLS) >= 5
    for url in WEB_URLS:
        assert url.startswith("http://")

def test_download_urls_not_empty():
    from bpi_vif_manager.simulation.traffic_gen import DOWNLOAD_URLS
    assert len(DOWNLOAD_URLS) >= 3
    for url in DOWNLOAD_URLS:
        assert url.startswith("http://")

def test_dns_domains_not_empty():
    from bpi_vif_manager.simulation.traffic_gen import DNS_DOMAINS
    assert len(DNS_DOMAINS) >= 4

def test_ping_targets_not_empty():
    from bpi_vif_manager.simulation.traffic_gen import PING_TARGETS
    assert len(PING_TARGETS) >= 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/test_traffic_gen.py -v`
Expected: FAIL — `ImportError`

- [ ] **Step 3: Define URL/target constants**

Add at the top of `traffic_gen.py` (after imports):

```python
WEB_URLS: list[str] = [
    "http://www.baidu.com",
    "http://news.baidu.com",
    "http://www.jd.com",
    "http://www.zhihu.com",
    "http://www.bilibili.com",
    "http://www.tmall.com",
    "http://www.taobao.com",
    "http://weibo.com",
]

DOWNLOAD_URLS: list[str] = [
    "http://mirrors.tencent.com/ubuntu/ls-lR.gz",
    "http://mirrors.huaweicloud.com/ubuntu/ls-lR.gz",
    "http://mirrors.aliyun.com/ubuntu/ls-lR.gz",
    "http://mirrors.tuna.tsinghua.edu.cn/ubuntu/ls-lR.gz",
    "http://cachefly.cachefly.net/10mb.test",
]

DNS_DOMAINS: list[str] = [
    "baidu.com",
    "qq.com",
    "taobao.com",
    "jd.com",
    "bilibili.com",
    "weibo.com",
]

PING_TARGETS: list[str] = [
    "223.5.5.5",
    "119.29.29.29",
    "qq.com",
]
```

- [ ] **Step 4: Run URL tests to verify they pass**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/test_traffic_gen.py -v`
Expected: PASS

- [ ] **Step 5: Write tests for command builders**

```python
def test_build_web_cmd():
    from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_web_cmd("phy1-sta0", "http://www.baidu.com")
    assert "--interface phy1-sta0" in cmd
    assert "-L" in cmd
    assert "http://www.baidu.com" in cmd
    assert "-o /dev/null" in cmd

def test_build_download_cmd():
    from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_download_cmd("phy1-sta0", "http://mirrors.tencent.com/ubuntu/ls-lR.gz", 5.0)
    assert "--interface phy1-sta0" in cmd
    assert "--limit-rate 5M" in cmd
    assert "-L" in cmd

def test_build_dns_cmd():
    from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_dns_cmd("baidu.com", "223.5.5.5")
    assert "nslookup" in cmd
    assert "baidu.com" in cmd
    assert "223.5.5.5" in cmd

def test_build_ping_cmd():
    from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator
    tg = TrafficGenerator("192.168.1.1")
    cmd = tg.build_ping_cmd("192.168.31.235", "223.5.5.5")
    assert "ping" in cmd
    assert "-I 192.168.31.235" in cmd
    assert "-c 1" in cmd
    assert "223.5.5.5" in cmd
```

- [ ] **Step 6: Run command builder tests to verify they fail**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/test_traffic_gen.py -v`
Expected: FAIL — `AttributeError: 'TrafficGenerator' has no attribute 'build_web_cmd'`

- [ ] **Step 7: Implement command builders**

Replace the `TrafficGenerator` class methods (keep the class, `__init__`, `_ssh_exec`, `get_gateway`, `setup_policy_routing`, `cleanup_policy_routing`, `get_traffic_stats`, and `stop_all_traffic` unchanged; remove `_build_http_cmd`, `_build_ping_cmd`, `_build_dns_cmd`, `_build_policy_routing_cmd`, `_build_cleanup_routing_cmd`, `start_vif_traffic`):

```python
def build_web_cmd(self, iface: str, url: str) -> str:
    return (
        f"curl -s -L --interface {iface} -o /dev/null "
        f"-w '%{{http_code}}' -m 15 {url}"
    )

def build_download_cmd(self, iface: str, url: str, rate_mbps: float) -> str:
    rate = f"{int(rate_mbps)}M"
    return (
        f"curl -s -L --interface {iface} --limit-rate {rate} "
        f"-o /dev/null -w '%{{http_code}}' -m 300 {url}"
    )

def build_dns_cmd(self, domain: str, dns_server: str) -> str:
    return f"nslookup {domain} {dns_server} 2>/dev/null"

def build_ping_cmd(self, source_ip: str, target: str) -> str:
    return f"ping -I {source_ip} -c 1 -W 3 {target}"

def exec_web(self, iface: str, url: str) -> bool:
    cmd = self.build_web_cmd(iface, url)
    out = self._ssh_exec(cmd)
    return out == "200"

def exec_download(self, iface: str, url: str, rate_mbps: float) -> bool:
    cmd = self.build_download_cmd(iface, url, rate_mbps)
    out = self._ssh_exec(cmd)
    return out in ("200", "206")

def exec_dns(self, domain: str, dns_server: str) -> bool:
    cmd = self.build_dns_cmd(domain, dns_server)
    out = self._ssh_exec(cmd)
    return "Address" in out or "answer" in out.lower()

def exec_ping(self, source_ip: str, target: str) -> bool:
    cmd = self.build_ping_cmd(source_ip, target)
    out = self._ssh_exec(cmd)
    return "0% packet loss" in out
```

- [ ] **Step 8: Run all traffic_gen tests**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/test_traffic_gen.py -v`
Expected: ALL PASS

- [ ] **Step 9: Commit**

```bash
git add src/bpi_vif_manager/simulation/traffic_gen.py tests/test_traffic_gen.py
git commit -m "refactor: rewrite traffic generator with built-in targets and result tracking"
```

---

### Task 3: Simulation Panel

**Files:**
- Modify: `src/bpi_vif_manager/gui/simulation_panel.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`

**Interfaces:**
- Consumes: `SimulationConfig`, `SimulationStatus`, `SimulationResult` (from Task 1)
- Produces: `SimulationPanel.get_config()`, `SimulationPanel.update_statuses()`, `SimulationPanel.set_running()` — consumed by Task 4

- [ ] **Step 1: Add new i18n keys**

Add to `src/bpi_vif_manager/gui/i18n.py` (in the `_TRANSLATIONS` dict):

```python
    # Simulation (revised)
    "sim_web": {"en": "Web Browsing", "zh": "Web 浏览"},
    "sim_download": {"en": "File Download", "zh": "文件下载"},
    "sim_dns": {"en": "DNS Query", "zh": "DNS 查询"},
    "sim_ping": {"en": "Ping", "zh": "Ping"},
    "sim_interval": {"en": "Interval", "zh": "间隔"},
    "sim_rate_limit": {"en": "Rate Limit", "zh": "限速"},
    "sim_target": {"en": "Target", "zh": "目标"},
    "sim_dns_server": {"en": "DNS Server", "zh": "DNS 服务器"},
    "sim_col_web": {"en": "Web", "zh": "Web"},
    "sim_col_download": {"en": "Download", "zh": "下载"},
    "sim_col_dns": {"en": "DNS", "zh": "DNS"},
    "sim_col_ping": {"en": "Ping", "zh": "Ping"},
```

Remove the old IPTV-related keys: `sim_enable_iptv`, `sim_iptv_group`, `sim_http_server`.

- [ ] **Step 2: Rewrite SimulationPanel**

Replace the entire `SimulationPanel` class in `simulation_panel.py`. The new panel has:

- **General config:** Duration spinbox only
- **Web section:** Checkbox + interval spinbox (default 10s)
- **Download section:** Checkbox + rate limit spinbox (default 5 Mbps) + interval spinbox (default 5s)
- **DNS section:** Checkbox + DNS server combo (223.5.5.5 / 119.29.29.29) + interval spinbox (default 5s)
- **Ping section:** Checkbox + target combo (223.5.5.5 / 119.29.29.29 / qq.com) + interval spinbox (default 1s)
- **Status table:** 8 columns — VIF, IP, RX Rate, TX Rate, Web, Download, DNS, Ping

```python
"""Simulation configuration and status panel."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr
from bpi_vif_manager.simulation.config import SimulationConfig, SimulationStatus


class SimulationPanel(QWidget):
    """Panel for configuring and monitoring traffic simulation."""

    start_requested = Signal(object)  # SimulationConfig
    stop_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        # ── General config ──
        self._general_group = QGroupBox(tr("sim_config"))
        gen_layout = QHBoxLayout(self._general_group)
        gen_layout.addWidget(QLabel(tr("sim_duration")))
        self._dur_spin = QSpinBox()
        self._dur_spin.setRange(1, 1440)
        self._dur_spin.setValue(10)
        self._dur_spin.setSuffix(" min")
        self._dur_spin.setMaximumWidth(110)
        gen_layout.addWidget(self._dur_spin)
        gen_layout.addStretch()
        layout.addWidget(self._general_group)

        # ── Web Browsing ──
        self._web_group = QGroupBox(tr("sim_web"))
        web_layout = QHBoxLayout(self._web_group)
        self._web_cb = QCheckBox()
        self._web_cb.setChecked(True)
        web_layout.addWidget(self._web_cb)
        web_layout.addWidget(QLabel(tr("sim_interval")))
        self._web_interval = QSpinBox()
        self._web_interval.setRange(1, 300)
        self._web_interval.setValue(10)
        self._web_interval.setSuffix(" s")
        self._web_interval.setMaximumWidth(90)
        web_layout.addWidget(self._web_interval)
        web_layout.addStretch()
        layout.addWidget(self._web_group)

        # ── File Download ──
        self._dl_group = QGroupBox(tr("sim_download"))
        dl_layout = QHBoxLayout(self._dl_group)
        self._dl_cb = QCheckBox()
        dl_layout.addWidget(self._dl_cb)
        dl_layout.addWidget(QLabel(tr("sim_rate_limit")))
        self._dl_rate = QDoubleSpinBox()
        self._dl_rate.setRange(0.1, 100.0)
        self._dl_rate.setValue(5.0)
        self._dl_rate.setSingleStep(1.0)
        self._dl_rate.setSuffix(" Mbps")
        self._dl_rate.setMaximumWidth(120)
        dl_layout.addWidget(self._dl_rate)
        dl_layout.addWidget(QLabel(tr("sim_interval")))
        self._dl_interval = QSpinBox()
        self._dl_interval.setRange(1, 300)
        self._dl_interval.setValue(5)
        self._dl_interval.setSuffix(" s")
        self._dl_interval.setMaximumWidth(90)
        dl_layout.addWidget(self._dl_interval)
        dl_layout.addStretch()
        layout.addWidget(self._dl_group)

        # ── DNS ──
        self._dns_group = QGroupBox(tr("sim_dns"))
        dns_layout = QHBoxLayout(self._dns_group)
        self._dns_cb = QCheckBox()
        dns_layout.addWidget(self._dns_cb)
        dns_layout.addWidget(QLabel(tr("sim_dns_server")))
        self._dns_combo = QComboBox()
        self._dns_combo.addItem("223.5.5.5 (Alibaba)", "223.5.5.5")
        self._dns_combo.addItem("119.29.29.29 (Tencent)", "119.29.29.29")
        self._dns_combo.setMaximumWidth(200)
        dns_layout.addWidget(self._dns_combo)
        dns_layout.addWidget(QLabel(tr("sim_interval")))
        self._dns_interval = QSpinBox()
        self._dns_interval.setRange(1, 300)
        self._dns_interval.setValue(5)
        self._dns_interval.setSuffix(" s")
        self._dns_interval.setMaximumWidth(90)
        dns_layout.addWidget(self._dns_interval)
        dns_layout.addStretch()
        layout.addWidget(self._dns_group)

        # ── Ping ──
        self._ping_group = QGroupBox(tr("sim_ping"))
        ping_layout = QHBoxLayout(self._ping_group)
        self._ping_cb = QCheckBox()
        ping_layout.addWidget(self._ping_cb)
        ping_layout.addWidget(QLabel(tr("sim_target")))
        self._ping_combo = QComboBox()
        self._ping_combo.addItem("223.5.5.5 (Alibaba DNS)", "223.5.5.5")
        self._ping_combo.addItem("119.29.29.29 (Tencent DNS)", "119.29.29.29")
        self._ping_combo.addItem("qq.com", "qq.com")
        self._ping_combo.setMaximumWidth(200)
        ping_layout.addWidget(self._ping_combo)
        ping_layout.addWidget(QLabel(tr("sim_interval")))
        self._ping_interval = QSpinBox()
        self._ping_interval.setRange(1, 300)
        self._ping_interval.setValue(1)
        self._ping_interval.setSuffix(" s")
        self._ping_interval.setMaximumWidth(90)
        ping_layout.addWidget(self._ping_interval)
        ping_layout.addStretch()
        layout.addWidget(self._ping_group)

        # ── Buttons ──
        btn_row = QHBoxLayout()
        self._start_btn = QPushButton(tr("sim_start"))
        self._start_btn.clicked.connect(self._on_start)
        btn_row.addWidget(self._start_btn)
        self._stop_btn = QPushButton(tr("sim_stop"))
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self.stop_requested)
        btn_row.addWidget(self._stop_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # ── Status table ──
        self._status_group = QGroupBox(tr("sim_status"))
        status_layout = QVBoxLayout(self._status_group)
        self._table = QTableWidget(0, 8)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(
            [
                tr("sim_col_vif"),
                tr("sim_col_ip"),
                tr("sim_col_rx"),
                tr("sim_col_tx"),
                tr("sim_col_web"),
                tr("sim_col_download"),
                tr("sim_col_dns"),
                tr("sim_col_ping"),
            ]
        )
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        status_layout.addWidget(self._table)
        layout.addWidget(self._status_group)

    def retranslate_ui(self) -> None:
        self._general_group.setTitle(tr("sim_config"))
        self._web_group.setTitle(tr("sim_web"))
        self._dl_group.setTitle(tr("sim_download"))
        self._dns_group.setTitle(tr("sim_dns"))
        self._ping_group.setTitle(tr("sim_ping"))
        self._start_btn.setText(tr("sim_start"))
        self._stop_btn.setText(tr("sim_stop"))
        self._status_group.setTitle(tr("sim_status"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("sim_col_vif"),
                tr("sim_col_ip"),
                tr("sim_col_rx"),
                tr("sim_col_tx"),
                tr("sim_col_web"),
                tr("sim_col_download"),
                tr("sim_col_dns"),
                tr("sim_col_ping"),
            ]
        )

    def get_config(self) -> SimulationConfig:
        return SimulationConfig(
            duration_minutes=self._dur_spin.value(),
            enable_web=self._web_cb.isChecked(),
            web_interval_sec=self._web_interval.value(),
            enable_download=self._dl_cb.isChecked(),
            download_rate_mbps=self._dl_rate.value(),
            download_interval_sec=self._dl_interval.value(),
            enable_dns=self._dns_cb.isChecked(),
            dns_server=self._dns_combo.currentData() or "223.5.5.5",
            dns_interval_sec=self._dns_interval.value(),
            enable_ping=self._ping_cb.isChecked(),
            ping_target=self._ping_combo.currentData() or "223.5.5.5",
            ping_interval_sec=self._ping_interval.value(),
        )

    def set_running(self, running: bool) -> None:
        self._start_btn.setEnabled(not running)
        self._stop_btn.setEnabled(running)
        for group in [
            self._general_group,
            self._web_group,
            self._dl_group,
            self._dns_group,
            self._ping_group,
        ]:
            group.setEnabled(not running)

    def _on_start(self) -> None:
        config = self.get_config()
        self.start_requested.emit(config)

    def update_statuses(self, statuses: list[SimulationStatus]) -> None:
        self._table.setRowCount(0)
        self._table.setRowCount(len(statuses))
        for i, s in enumerate(statuses):
            self._table.setItem(i, 0, QTableWidgetItem(str(s.vif_index)))
            self._table.setItem(i, 1, QTableWidgetItem(s.ip or "—"))
            self._table.setItem(i, 2, QTableWidgetItem(self._format_rate(s.rx_rate)))
            self._table.setItem(i, 3, QTableWidgetItem(self._format_rate(s.tx_rate)))
            self._table.setItem(i, 4, QTableWidgetItem(s.web_result.display))
            self._table.setItem(i, 5, QTableWidgetItem(s.download_result.display))
            self._table.setItem(i, 6, QTableWidgetItem(s.dns_result.display))
            self._table.setItem(i, 7, QTableWidgetItem(s.ping_result.display))

    @staticmethod
    def _format_rate(rate_bytes: float) -> str:
        if rate_bytes <= 0:
            return "—"
        if rate_bytes >= 1_000_000:
            return f"{rate_bytes / 1_000_000:.1f} MB/s"
        if rate_bytes >= 1_000:
            return f"{rate_bytes / 1_000:.1f} KB/s"
        return f"{rate_bytes:.0f} B/s"
```

- [ ] **Step 3: Run lint**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run ruff check src/bpi_vif_manager/gui/simulation_panel.py src/bpi_vif_manager/gui/i18n.py && uv run ruff format --check src/bpi_vif_manager/gui/simulation_panel.py src/bpi_vif_manager/gui/i18n.py`
Expected: ALL PASS

- [ ] **Step 4: Commit**

```bash
git add src/bpi_vif_manager/gui/simulation_panel.py src/bpi_vif_manager/gui/i18n.py
git commit -m "refactor: rewrite simulation panel with built-in targets and result display"
```

---

### Task 4: MainWindow Integration

**Files:**
- Modify: `src/bpi_vif_manager/gui/main_window.py`
- Modify: `src/bpi_vif_manager/gui/workers.py`

**Interfaces:**
- Consumes: `SimulationConfig`, `SimulationStatus`, `TrafficGenerator`, `SimulationPanel` (from Tasks 1-3)
- Produces: Working simulation flow end-to-end

- [ ] **Step 1: Rewrite SimulationWorker in workers.py**

Replace the existing `SimulationWorker` class. The new worker runs a Python loop that dispatches individual SSH commands per VIF, collects results, and emits status updates:

```python
class SimulationWorker(QThread):
    """Run traffic simulation on BPi VIFs via SSH command loops."""

    log = Signal(str, str)  # message, level
    status_update = Signal(list)  # list[SimulationStatus]
    completed = Signal()

    def __init__(
        self,
        traffic_gen: TrafficGenerator,
        config: SimulationConfig,
        vif_list: list[dict],
        parent=None,
    ):
        super().__init__(parent)
        self.traffic_gen = traffic_gen
        self.config = config
        self.vif_list = vif_list  # [{"index", "iface", "ip", "gateway"}]
        self._running = True

    def cancel(self) -> None:
        self._running = False

    def run(self) -> None:
        import time
        from itertools import cycle

        from bpi_vif_manager.simulation.traffic_gen import (
            DNS_DOMAINS,
            DOWNLOAD_URLS,
            PING_TARGETS,
            WEB_URLS,
        )

        # Setup policy routing for all VIFs
        for vif in self.vif_list:
            table_id = 200 + vif["index"]
            self.traffic_gen.setup_policy_routing(
                vif["ip"], vif["gateway"], vif["iface"], table_id
            )

        # Build status objects
        statuses: list[SimulationStatus] = []
        for vif in self.vif_list:
            s = SimulationStatus(
                vif_index=vif["index"],
                iface=vif["iface"],
                ip=vif["ip"],
            )
            active = []
            if self.config.enable_web:
                active.append("Web")
            if self.config.enable_download:
                active.append("DL")
            if self.config.enable_dns:
                active.append("DNS")
            if self.config.enable_ping:
                active.append("Ping")
            s.active_types = active
            statuses.append(s)

        web_cycle = cycle(WEB_URLS)
        dl_cycle = cycle(DOWNLOAD_URLS)
        dns_cycle = cycle(DNS_DOMAINS)
        ping_cycle = cycle(PING_TARGETS)

        start_time = time.time()
        duration_sec = self.config.duration_minutes * 60
        last_web: dict[int, float] = {}
        last_dl: dict[int, float] = {}
        last_dns: dict[int, float] = {}
        last_ping: dict[int, float] = {}
        prev_rx: dict[int, int] = {}
        prev_tx: dict[int, int] = {}
        prev_time: dict[int, float] = {}

        while self._running and (time.time() - start_time) < duration_sec:
            now = time.time()
            for s in statuses:
                idx = s.vif_index

                # Web browsing
                if self.config.enable_web:
                    last = last_web.get(idx, 0)
                    if now - last >= self.config.web_interval_sec:
                        url = next(web_cycle)
                        ok = self.traffic_gen.exec_web(s.iface, url)
                        s.web_result.attempts += 1
                        if ok:
                            s.web_result.successes += 1
                        else:
                            s.web_result.failures += 1
                        last_web[idx] = now

                # File download
                if self.config.enable_download:
                    last = last_dl.get(idx, 0)
                    if now - last >= self.config.download_interval_sec:
                        url = next(dl_cycle)
                        ok = self.traffic_gen.exec_download(
                            s.iface, url, self.config.download_rate_mbps
                        )
                        s.download_result.attempts += 1
                        if ok:
                            s.download_result.successes += 1
                        else:
                            s.download_result.failures += 1
                        last_dl[idx] = now

                # DNS
                if self.config.enable_dns:
                    last = last_dns.get(idx, 0)
                    if now - last >= self.config.dns_interval_sec:
                        domain = next(dns_cycle)
                        ok = self.traffic_gen.exec_dns(
                            domain, self.config.dns_server
                        )
                        s.dns_result.attempts += 1
                        if ok:
                            s.dns_result.successes += 1
                        else:
                            s.dns_result.failures += 1
                        last_dns[idx] = now

                # Ping
                if self.config.enable_ping:
                    last = last_ping.get(idx, 0)
                    if now - last >= self.config.ping_interval_sec:
                        target = next(ping_cycle)
                        ok = self.traffic_gen.exec_ping(s.ip, target)
                        s.ping_result.attempts += 1
                        if ok:
                            s.ping_result.successes += 1
                        else:
                            s.ping_result.failures += 1
                        last_ping[idx] = now

                # Traffic stats
                stats = self.traffic_gen.get_traffic_stats(s.iface)
                s.rx_bytes = stats.get("rx_bytes", 0)
                s.tx_bytes = stats.get("tx_bytes", 0)
                if idx in prev_rx:
                    dt = now - prev_time.get(idx, now)
                    if dt > 0:
                        s.rx_rate = (s.rx_bytes - prev_rx[idx]) / dt
                        s.tx_rate = (s.tx_bytes - prev_tx[idx]) / dt
                prev_rx[idx] = s.rx_bytes
                prev_tx[idx] = s.tx_bytes
                prev_time[idx] = now

            self.status_update.emit(statuses)
            self.msleep(1000)

        # Cleanup
        self.traffic_gen.stop_all_traffic()
        for vif in self.vif_list:
            table_id = 200 + vif["index"]
            self.traffic_gen.cleanup_policy_routing(vif["ip"], table_id)

        self.completed.emit()
```

- [ ] **Step 2: Update `_on_start_simulation` in main_window.py**

Replace the existing `_on_start_simulation` method. Remove the IGMP manager import and usage:

```python
def _on_start_simulation(self, config: SimulationConfig) -> None:
    if not self._manager:
        return
    vif_list: list[dict] = []
    try:
        iface_statuses = self._manager.get_interface_statuses()
    except Exception:
        iface_statuses = {}

    traffic_gen = TrafficGenerator(self._conn_bar.get_host(), self._conn_bar.get_username())

    for radio, indices in self._vif_indices.items():
        for idx in indices:
            try:
                phy_idx = int(radio.replace("radio", ""))
                iface = f"phy{phy_idx}-sta{idx}"
            except ValueError:
                iface = f"sta{idx}"
            net_name = self._manager.get_vif_network_name(idx)
            info = iface_statuses.get(net_name, {})
            ip = info.get("ip", "")
            if not ip:
                continue
            gateway = traffic_gen.get_gateway(iface)
            if not gateway:
                parts = ip.split(".")
                gateway = f"{parts[0]}.{parts[1]}.{parts[2]}.1"
            vif_list.append({"index": idx, "iface": iface, "ip": ip, "gateway": gateway})

    if not vif_list:
        self._log_panel.log(tr("sim_no_vifs"), "WARN")
        return

    self._log_panel.log(tr("sim_starting", count=len(vif_list)))
    self._sim_panel.set_running(True)

    self._sim_worker = SimulationWorker(traffic_gen, config, vif_list, self)
    self._sim_worker.log.connect(self._log_panel.log)
    self._sim_worker.status_update.connect(self._sim_panel.update_statuses)
    self._sim_worker.completed.connect(self._on_simulation_completed)
    self._sim_worker.start()
```

- [ ] **Step 3: Remove IGMP imports from main_window.py**

Remove these lines from main_window.py:
- `from bpi_vif_manager.simulation.igmp_config import IgmpManager`
- `from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator` — keep this one, it's still needed

Keep the `TrafficGenerator` import. Remove only the `IgmpManager` import.

- [ ] **Step 4: Delete igmp_config.py**

```bash
git rm src/bpi_vif_manager/simulation/igmp_config.py
```

- [ ] **Step 5: Run lint and tests**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run ruff check src/ tests/ && uv run ruff format --check src/ tests/ && uv run pytest tests/ -v`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add src/bpi_vif_manager/gui/main_window.py src/bpi_vif_manager/gui/workers.py
git rm src/bpi_vif_manager/simulation/igmp_config.py
git commit -m "refactor: integrate new simulation worker and remove IPTV/IGMP"
```

---

### Task 5: Final Cleanup and Integration Test

**Files:**
- Modify: `src/bpi_vif_manager/gui/i18n.py` (remove stale keys)
- Verify: all tests pass, lint clean

- [ ] **Step 1: Remove stale i18n keys**

Remove these keys from `i18n.py`:
- `sim_enable_iptv`
- `sim_iptv_group`
- `sim_http_server`
- `sim_enable_http` (replaced by `sim_web`)
- `sim_enable_ping` (replaced by `sim_ping`)
- `sim_enable_dns` (replaced by `sim_dns`)

Keep these keys (still used):
- `sim_config`, `sim_duration`, `sim_bandwidth` (bandwidth still used for download rate)
- `sim_start`, `sim_stop`, `sim_status`
- `sim_col_vif`, `sim_col_iface`, `sim_col_ip`, `sim_col_rx`, `sim_col_tx`, `sim_col_active`
- `sim_no_vifs`, `sim_starting`, `sim_stopping`, `sim_completed`

- [ ] **Step 2: Run full test suite**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run pytest tests/ -v`
Expected: ALL PASS

- [ ] **Step 3: Run full lint**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run ruff check src/ tests/ && uv run ruff format --check src/ tests/`
Expected: ALL PASS

- [ ] **Step 4: Launch GUI for manual verification**

Run: `cd /Users/yifan/projects/bpi-vif-manager && uv run bpi-vif-manager`

Verify:
- Simulation tab shows 4 sections: Web, Download, DNS, Ping
- Each section has checkbox + config options
- Status table has 8 columns with result display
- Start/Stop buttons work

- [ ] **Step 5: Commit final cleanup**

```bash
git add src/bpi_vif_manager/gui/i18n.py
git commit -m "chore: remove stale i18n keys from old simulation"
```