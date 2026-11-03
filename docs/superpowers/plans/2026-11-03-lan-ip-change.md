# BPi LAN IP 修改功能 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在系统信息页新增修改 BPi 自身 LAN IP 的入口，写入后自动重连到新地址并恢复工作状态。

**Architecture:** 校验与重连探测放进无 Qt 依赖的 `lan_ip.py` 纯逻辑模块（可独立单测）；`WirelessManager.set_lan_ip` 负责 UCI 写入；`ChangeLanIpWorker`（QThread）串起"写入 → SSH 重载网络 → 探测新地址 → 重新登录"；`SystemPanel` 提供 UI，`MainWindow` 负责守卫、接线与重连后的状态恢复（复用现有 `_on_connected`）。

**Tech Stack:** Python 3.12（≥3.10）、PySide6 (QThread/Signal)、标准库 `ipaddress`、现有 ubus/SSH 通道。无新依赖。

**Spec:** `docs/superpowers/specs/2026-11-03-lan-ip-change-design.md`

## Global Constraints

- 本机无 `uv`：所有命令用 `python -m pytest`、`python -m ruff`（Task 1 首步安装 `pytest`、`ruff`）。
- ruff：line-length 100，select = E,F,I,N,W,UP；pyright strict（若 `pyright` 可用则跑）。
- 所有用户可见字符串经 `tr()`，`i18n._TRANSLATIONS` 中每个新键必须同时有 `en` 和 `zh`。
- 网络 I/O 一律在 QThread worker 中执行，UI 更新只经 Signal；不阻塞主线程。
- 只改 `network.lan.ipaddr`：不动子网掩码、DHCP 池、端口。
- 连接栏默认地址保持 `192.168.1.1`，不持久化任何地址。
- 重连探测参数：`timeout_s=90`、`interval_s=2`（设计文档定值，微调需回看 spec）。
- 每个任务以 `git commit` 结束；仓库已有提交历史（base f66976e），git 身份已配置。

## Review Focus

以下输入/失败模式没有被现有测试覆盖，最可能在真机上咬人；每条由所属任务的测试钉住：

1. **新 IP 与当前相同或格式非法** → 必须拒绝且不触发任何写操作。钉在 Task 1：`tests/test_lan_ip.py` 的 `test_same_as_current_raises`、`test_invalid_format_raises`。
2. **设备在探测窗口内一直不可达** → 必须在 90s 时抛 `LanIpError`，不得无限循环。钉在 Task 2：`test_timeout_raises_lan_ip_error`。
3. **网络重载使 SSH 超时/断开** → 属预期，必须继续探测，不得当作失败终止。钉在 Task 4：`test_ssh_timeout_still_reconnects`。
4. **UCI 写入失败**（ubus 拒绝等）→ 必须在断连前以 stage="write" 报错，且不执行 SSH 重载。钉在 Task 4：`test_write_failure_reports_write_stage`。
5. **抓包/仿真/VIF 操作进行中** → 修改必须被拒绝并记日志。钉在 Task 6：`tests/test_main_window.py` 的三个守卫测试。

## 文件结构

| 文件 | 职责 | 动作 |
|------|------|------|
| `src/bpi_vif_manager/lan_ip.py` | 校验 + 重连探测纯逻辑（无 Qt） | 新建 |
| `src/bpi_vif_manager/wireless_manager.py` | 追加 `set_lan_ip()` | 修改 |
| `src/bpi_vif_manager/gui/workers.py` | 追加 `ChangeLanIpWorker` | 修改 |
| `src/bpi_vif_manager/gui/system_panel.py` | LAN 组 UI + 信号 | 修改 |
| `src/bpi_vif_manager/gui/connection_bar.py` | 追加 `set_host()` | 修改 |
| `src/bpi_vif_manager/gui/main_window.py` | 守卫、接线、状态恢复 | 修改 |
| `src/bpi_vif_manager/gui/i18n.py` | 新翻译键（en+zh） | 修改 |
| `tests/conftest.py` | `qapp` 会话 fixture | 修改 |
| `tests/test_lan_ip.py` | 校验 + 探测测试 | 新建 |
| `tests/test_wireless_manager.py` | 追加 `set_lan_ip` 测试 | 修改 |
| `tests/test_lan_ip_worker.py` | worker 三条路径测试 | 新建 |
| `tests/test_system_panel.py` | 面板 UI 测试 | 新建 |
| `tests/test_connection_bar.py` | `set_host` 测试 | 新建 |
| `tests/test_main_window.py` | 守卫测试 | 新建 |

---

### Task 1: `validate_lan_ip` 校验函数

**Files:**
- Create: `src/bpi_vif_manager/lan_ip.py`
- Test: `tests/test_lan_ip.py`

**Interfaces:**
- Produces: `validate_lan_ip(new_ip: str, current_ip: str) -> str` — 返回去空格后的合法 IPv4 字符串；输入为空、非合法 IPv4、或与 `current_ip`（同样去空格）相同时抛 `ValueError`（英文消息，与现有错误日志风格一致）。

- [ ] **Step 0: 安装测试工具（本机首次）**

Run: `python -m pip install pytest ruff`
Expected: 成功安装（若已安装则为 already satisfied）

- [ ] **Step 1: 写失败测试**

新建 `tests/test_lan_ip.py`：

```python
import pytest

from bpi_vif_manager.lan_ip import validate_lan_ip


def test_valid_ip_returns_stripped():
    assert validate_lan_ip(" 192.168.2.1 ", "192.168.1.1") == "192.168.2.1"


def test_invalid_format_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("192.168.1", "192.168.1.1")


def test_empty_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("", "192.168.1.1")


def test_same_as_current_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("192.168.1.1", "192.168.1.1")


def test_ipv6_raises():
    with pytest.raises(ValueError):
        validate_lan_ip("fe80::1", "192.168.1.1")
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_lan_ip.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'bpi_vif_manager.lan_ip'`

- [ ] **Step 3: 实现 `validate_lan_ip`**

在 `src/bpi_vif_manager/lan_ip.py` 中实现（模块 docstring 说明用途）：用 `ipaddress.IPv4Address` 解析 `new_ip.strip()`，捕获 `ipaddress.AddressValueError` 转为 `ValueError("Invalid IPv4 address: {value}")`；空串与"与当前相同"分别抛带原因的 `ValueError`；成功返回 `str(ip)`。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_lan_ip.py -v`
Expected: 5 passed

- [ ] **Step 5: Lint 并提交**

Run: `python -m ruff check src/ tests/ && python -m ruff format --check src/ tests/`
Expected: 无违规

```bash
git add src/bpi_vif_manager/lan_ip.py tests/test_lan_ip.py
git commit -m "feat: add LAN IP validation helper"
```

---

### Task 2: `probe_login` 重连探测

**Files:**
- Modify: `src/bpi_vif_manager/lan_ip.py`
- Test: `tests/test_lan_ip.py`（追加）

**Interfaces:**
- Consumes: `UbusClient(host=...)`、`UbusClient.login(username, password) -> bool`（现有，见 `ubus_client.py`）
- Produces:
  - `class LanIpError(Exception)`
  - `probe_login(host: str, username: str, password: str, *, timeout_s: float = 90.0, interval_s: float = 2.0, sleep: Callable[[float], None] = time.sleep, client_factory: Callable[[str], UbusClient] = UbusClient) -> UbusClient`
  - 行为：循环尝试 `client_factory(host)` + `login()`；任一步失败（含异常）则 `sleep(interval_s)` 后重试；超过 `timeout_s` 抛 `LanIpError`，消息含 `host` 与秒数；成功返回已认证 client。`login()` 无法区分密码错误与连接失败（`ubus_client.py` 中均返回 False），因此统一重试到超时——密码刚在旧地址验证过，属可接受。

- [ ] **Step 1: 写失败测试**

在 `tests/test_lan_ip.py` 追加（`from unittest.mock import MagicMock`；导入 `probe_login, LanIpError`）：

```python
def test_probe_success_first_try():
    client = MagicMock()
    client.login.return_value = True
    factory = MagicMock(return_value=client)
    sleeps: list[float] = []
    result = probe_login("192.168.2.1", "root", "pw", sleep=sleeps.append, client_factory=factory)
    assert result is client
    factory.assert_called_once_with("192.168.2.1")
    client.login.assert_called_once_with("root", "pw")
    assert sleeps == []


def test_probe_retries_until_success():
    clients = []
    for ok in (False, False, True):
        c = MagicMock()
        c.login.return_value = ok
        clients.append(c)
    factory = MagicMock(side_effect=clients)
    sleeps: list[float] = []
    result = probe_login(
        "192.168.2.1", "root", "pw",
        timeout_s=10, interval_s=2, sleep=sleeps.append, client_factory=factory,
    )
    assert result is clients[2]
    assert factory.call_count == 3
    assert sleeps == [2, 2]


def test_timeout_raises_lan_ip_error():
    client = MagicMock()
    client.login.return_value = False
    factory = MagicMock(return_value=client)
    sleeps: list[float] = []
    with pytest.raises(LanIpError) as exc:
        probe_login(
            "192.168.2.1", "root", "pw",
            timeout_s=0.01, interval_s=0.01, sleep=sleeps.append, client_factory=factory,
        )
    assert "192.168.2.1" in str(exc.value)


def test_factory_exception_is_retried():
    factory = MagicMock(side_effect=ConnectionRefusedError("refused"))
    sleeps: list[float] = []
    with pytest.raises(LanIpError):
        probe_login(
            "192.168.2.1", "root", "pw",
            timeout_s=0.01, interval_s=0.01, sleep=sleeps.append, client_factory=factory,
        )
    assert factory.call_count >= 1
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_lan_ip.py -v`
Expected: FAIL，`ImportError: cannot import name 'probe_login'`

- [ ] **Step 3: 实现 `probe_login` 与 `LanIpError`**

在 `lan_ip.py` 追加。算法要点（签名已定，此处为唯一需说明的时序逻辑）：`deadline = time.monotonic() + timeout_s`；每次迭代先建 client 再 `login()`，成功即返回；失败后若 `time.monotonic() >= deadline` 则抛 `LanIpError(f"Device at {host} not reachable within {timeout_s:.0f}s")`，否则 `sleep(interval_s)`；`client_factory` 与 `login` 的异常一律 `except Exception` 后走同一重试路径。首次迭代即超时（`timeout_s=0.01`）时也必须至少尝试一次再判断。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_lan_ip.py -v`
Expected: 9 passed（5 校验 + 4 探测）

- [ ] **Step 5: Lint 并提交**

Run: `python -m ruff check src/ tests/`
Expected: 无违规

```bash
git add src/bpi_vif_manager/lan_ip.py tests/test_lan_ip.py
git commit -m "feat: add reconnect probe with timeout"
```

---

### Task 3: `WirelessManager.set_lan_ip`

**Files:**
- Modify: `src/bpi_vif_manager/wireless_manager.py`
- Test: `tests/test_wireless_manager.py`（追加）

**Interfaces:**
- Consumes: `UbusClient.uci_set(config, section, values) -> bool`、`UbusClient.uci_commit(config) -> bool`（现有）
- Produces: `WirelessManager.set_lan_ip(ip: str) -> None` — 写 `network.lan.ipaddr` 并 commit；异常直接向上传播（由 worker 捕获）。此调用只落盘不生效，生效由 Task 4 的网络重载完成。

- [ ] **Step 1: 写失败测试**

在 `tests/test_wireless_manager.py` 追加（文件顶部已有 `from unittest.mock import MagicMock` 则复用，否则补导入）：

```python
def test_set_lan_ip_writes_and_commits():
    client = MagicMock()
    wm = WirelessManager(client)
    wm.set_lan_ip("192.168.2.1")
    client.uci_set.assert_called_once_with("network", "lan", {"ipaddr": "192.168.2.1"})
    client.uci_commit.assert_called_once_with("network")


def test_set_lan_ip_propagates_error():
    client = MagicMock()
    client.uci_set.side_effect = RuntimeError("ubus rejected")
    wm = WirelessManager(client)
    with pytest.raises(RuntimeError):
        wm.set_lan_ip("192.168.2.1")
    client.uci_commit.assert_not_called()
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_wireless_manager.py -v`
Expected: 新增 2 项 FAIL，`AttributeError: ... no attribute 'set_lan_ip'`（原有测试保持通过）

- [ ] **Step 3: 实现 `set_lan_ip`**

在 `wireless_manager.py` 中 `renew_dhcp` 之后追加：两行调用（`self._client.uci_set("network", "lan", {"ipaddr": ip})` 与 `self._client.uci_commit("network")`），docstring 注明"pending until network reload"。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_wireless_manager.py -v`
Expected: 全部 passed

- [ ] **Step 5: Lint 并提交**

Run: `python -m ruff check src/ tests/`
Expected: 无违规

```bash
git add src/bpi_vif_manager/wireless_manager.py tests/test_wireless_manager.py
git commit -m "feat: add WirelessManager.set_lan_ip"
```

---

### Task 4: `ChangeLanIpWorker`

**Files:**
- Modify: `src/bpi_vif_manager/gui/workers.py`
- Test: `tests/test_lan_ip_worker.py`

**Interfaces:**
- Consumes: `WirelessManager.set_lan_ip`（Task 3）、`probe_login`/`LanIpError`（Task 2）、`ssh_exec(host, username, cmd, timeout=15)`（`bpi_vif_manager.simulation._ssh`）、`WirelessManager(client, username)`、`WirelessManager.get_radios() -> list[RadioInfo]`
- Produces:

```python
class ChangeLanIpWorker(QThread):
    log = Signal(str, str)          # message, level ("INFO"/"WARN"/"ERROR")
    success = Signal(object, list)  # WirelessManager, list[RadioInfo]（与 ConnectWorker.success 同形）
    error = Signal(str, str)        # stage: "write" | "reconnect"，detail: 英文原因

    def __init__(self, manager: WirelessManager, host: str, username: str,
                 password: str, new_ip: str, parent=None)
```

- 模块级导入（供测试 monkeypatch）：`from bpi_vif_manager.lan_ip import LanIpError, probe_login`、`from bpi_vif_manager.simulation._ssh import ssh_exec`。

- [ ] **Step 1: 写失败测试**

新建 `tests/test_lan_ip_worker.py`：

```python
import subprocess
from unittest.mock import MagicMock

from bpi_vif_manager.gui.workers import ChangeLanIpWorker
from bpi_vif_manager.lan_ip import LanIpError


def _make_worker(manager):
    return ChangeLanIpWorker(
        manager, "192.168.1.1", "root", "pw", "192.168.2.1", parent=None
    )


def test_write_failure_reports_write_stage(monkeypatch):
    manager = MagicMock()
    manager.set_lan_ip.side_effect = RuntimeError("ubus rejected")
    worker = _make_worker(manager)
    errors, successes, ssh_calls = [], [], []
    worker.error.connect(lambda stage, detail: errors.append((stage, detail)))
    worker.success.connect(lambda *_: successes.append(True))
    monkeypatch.setattr("bpi_vif_manager.gui.workers.ssh_exec",
                        lambda *a, **k: ssh_calls.append(a))
    worker.run()
    assert errors and errors[0][0] == "write"
    assert "ubus rejected" in errors[0][1]
    assert successes == []
    assert ssh_calls == []


def test_ssh_timeout_still_reconnects(monkeypatch):
    manager = MagicMock()
    worker = _make_worker(manager)
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.ssh_exec",
        MagicMock(side_effect=subprocess.TimeoutExpired(cmd="ssh", timeout=20)),
    )
    new_client = MagicMock()
    probe = MagicMock(return_value=new_client)
    monkeypatch.setattr("bpi_vif_manager.gui.workers.probe_login", probe)
    monkeypatch.setattr(
        "bpi_vif_manager.wireless_manager.WirelessManager.get_radios",
        lambda self: [],
    )
    successes, errors = [], []
    worker.success.connect(lambda *_: successes.append(True))
    worker.error.connect(lambda stage, detail: errors.append(stage))
    worker.run()
    assert manager.set_lan_ip.call_args.args == ("192.168.2.1",)
    probe.assert_called_once_with("192.168.2.1", "root", "pw")
    assert len(successes) == 1 and errors == []


def test_reconnect_failure_reports_reconnect_stage(monkeypatch):
    manager = MagicMock()
    worker = _make_worker(manager)
    monkeypatch.setattr("bpi_vif_manager.gui.workers.ssh_exec",
                        MagicMock(return_value=None))
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.probe_login",
        MagicMock(side_effect=LanIpError("Device at 192.168.2.1 not reachable within 90s")),
    )
    errors, successes = [], []
    worker.error.connect(lambda stage, detail: errors.append(stage))
    worker.success.connect(lambda *_: successes.append(True))
    worker.run()
    assert errors == ["reconnect"]
    assert successes == []
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_lan_ip_worker.py -v`
Expected: FAIL，`ImportError: cannot import name 'ChangeLanIpWorker'`

- [ ] **Step 3: 实现 `ChangeLanIpWorker`**

在 `workers.py` 末尾追加（`run()` 内的顺序即流程，信号签名已定）：

1. `log` "Changing LAN IP to {new_ip} (writing UCI)..." → `self.manager.set_lan_ip(self.new_ip)`；异常则 `error.emit("write", str(e))` 并 return。
2. `log` "Reloading network..." → `ssh_exec(self.host, self.username, "/etc/init.d/network reload", timeout=20)`；`except Exception`（含 `subprocess.TimeoutExpired`）→ `log` WARN "Network reload connection closed (expected); proceeding to reconnect..."，**不 return**。
3. `log` "Waiting for device at {new_ip}..." → `client = probe_login(self.new_ip, self.username, self.password)`；`except LanIpError as e` → `error.emit("reconnect", str(e))` 并 return。
4. `wm = WirelessManager(client, self.username)`；`radios = wm.get_radios()`；异常 → `error.emit("reconnect", str(e))` 并 return。
5. `success.emit(wm, radios)`。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_lan_ip_worker.py -v`
Expected: 3 passed

- [ ] **Step 5: 全量回归 + Lint + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/`
Expected: 全部 passed，无违规

```bash
git add src/bpi_vif_manager/gui/workers.py tests/test_lan_ip_worker.py
git commit -m "feat: add ChangeLanIpWorker with write/reconnect stages"
```

---

### Task 5: SystemPanel LAN 组 + i18n + qapp fixture

**Files:**
- Modify: `src/bpi_vif_manager/gui/system_panel.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`
- Modify: `tests/conftest.py`
- Test: `tests/test_system_panel.py`

**Interfaces:**
- Consumes: `tr(key, **kwargs)`（现有）
- Produces:
  - 信号：`lan_ip_apply_requested = Signal(str)` — 携带输入框原文（校验在 MainWindow）
  - `update_lan_ip(ip: str) -> None` — 当前 IP 标签显示为 `{tr('current_lan_ip')} {ip}`
  - `set_lan_ip_enabled(enabled: bool) -> None` — 只开关输入框与应用按钮（组始终可见）
  - `retranslate_ui()` 覆盖新控件
  - i18n 新键（en / zh）：`lan_network`（LAN Network / LAN 网络）、`current_lan_ip`（Current LAN IP: / 当前 LAN IP:）、`new_lan_ip`（New LAN IP: / 新 LAN IP:）、`apply`（Apply / 应用）、`lan_ip_warning`（"Applying will drop the connection and auto-reconnect to the new address." / "应用将立即断开连接，并自动重连到新地址。"）
  - `conftest.py` 提供 `qapp` 会话级 fixture（`QApplication.instance() or QApplication([])`）

- [ ] **Step 1: 写失败测试**

新建 `tests/test_system_panel.py`：

```python
from bpi_vif_manager.gui.system_panel import SystemPanel


def test_lan_group_initially_disabled(qapp):
    panel = SystemPanel()
    assert not panel._lan_input.isEnabled()
    assert not panel._lan_apply_btn.isEnabled()


def test_set_lan_ip_enabled_toggles_controls(qapp):
    panel = SystemPanel()
    panel.set_lan_ip_enabled(True)
    assert panel._lan_input.isEnabled() and panel._lan_apply_btn.isEnabled()
    panel.set_lan_ip_enabled(False)
    assert not panel._lan_input.isEnabled()


def test_update_lan_ip_shows_value(qapp):
    panel = SystemPanel()
    panel.update_lan_ip("192.168.2.1")
    assert "192.168.2.1" in panel._lan_current_label.text()


def test_apply_click_emits_raw_input(qapp):
    panel = SystemPanel()
    got: list[str] = []
    panel.lan_ip_apply_requested.connect(got.append)
    panel._lan_input.setText("10.0.0.1")
    panel._lan_apply_btn.click()
    assert got == ["10.0.0.1"]
```

并在 `tests/conftest.py` 追加 `qapp` fixture（session 作用域，返回已存在或新建的 `QApplication`）。

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_system_panel.py -v`
Expected: FAIL，`AttributeError: 'SystemPanel' object has no attribute '_lan_input'`（或 fixture 缺失错误）

- [ ] **Step 3: 实现面板、翻译键与 fixture**

- `i18n.py`：在 `_TRANSLATIONS` 的 system 区块（`refresh` 键附近）追加 5 个新键（en+zh 齐全）。
- `system_panel.py`：风扇组之后、刷新按钮之前插入 `QGroupBox(tr("lan_network"))`，内含 `_lan_current_label`（初始 `f"{tr('current_lan_ip')}: —"`）、`_lan_input`（QLineEdit，maximumWidth 200）、`_lan_apply_btn`（QPushButton(tr("apply"))）、警示标签（`tr("lan_ip_warning")`，启用 `setWordWrap(True)`）。构造末尾调用 `set_lan_ip_enabled(False)`；`_lan_apply_btn.clicked` → `self.lan_ip_apply_requested.emit(self._lan_input.text())`；`update_lan_ip`、`set_lan_ip_enabled` 按 Interfaces 实现；`retranslate_ui` 补齐。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_system_panel.py -v`
Expected: 4 passed

- [ ] **Step 5: 全量回归 + Lint + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/`
Expected: 全部 passed（既有 41 项 + 新增），无违规

```bash
git add src/bpi_vif_manager/gui/system_panel.py src/bpi_vif_manager/gui/i18n.py tests/conftest.py tests/test_system_panel.py
git commit -m "feat: add LAN network group to system panel"
```

---

### Task 6: ConnectionBar.set_host、MainWindow 接线与守卫

**Files:**
- Modify: `src/bpi_vif_manager/gui/connection_bar.py`
- Modify: `src/bpi_vif_manager/gui/main_window.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`
- Test: `tests/test_connection_bar.py`、`tests/test_main_window.py`

**Interfaces:**
- Consumes: 前面全部任务的产出；现有 `_on_connected(manager, radios)`（`main_window.py:312`，重连成功后复用它完成轮询/刷新/面板重置）、`_on_disconnect()`（`main_window.py:342`）
- Produces:
  - `ConnectionBar.set_host(host: str) -> None`（更新地址输入框文本）
  - `MainWindow._on_apply_lan_ip(new_ip: str) -> None`（槽，接 `lan_ip_apply_requested`）
  - `MainWindow` 新增状态：`self._sim_running: bool`、`self._lan_ip_worker`、`self._pending_lan_ip: str`
  - i18n 新键（en+zh）：`lan_ip_busy`（"Stop capture, simulation, and VIF operations first." / "请先停止抓包、仿真和 VIF 操作。"）、`lan_ip_success`（"LAN IP changed to {ip}. Reconnected." / "LAN IP 已改为 {ip}，重连成功。"）、`lan_ip_write_error`（"Failed to change LAN IP: {error}" / "修改 LAN IP 失败: {error}"）、`lan_ip_reconnect_error`（"LAN IP is now {ip}, but reconnect failed: {error}. Make sure this PC is on the new subnet (Windows: ipconfig /renew, or replug the cable), then enter {ip} in the connection bar and connect manually." / "LAN IP 已改为 {ip}，但重连失败: {error}。请确认 PC 已获取新网段 IP（可执行 ipconfig /renew 或重新插拔网线），然后在连接栏输入 {ip} 手动连接。"）

- [ ] **Step 1: 写失败测试**

新建 `tests/test_connection_bar.py`：

```python
from bpi_vif_manager.gui.connection_bar import ConnectionBar


def test_set_host_updates_field(qapp):
    bar = ConnectionBar()
    bar.set_host("192.168.2.1")
    assert bar.get_host() == "192.168.2.1"
```

新建 `tests/test_main_window.py`：

```python
from unittest.mock import MagicMock

from bpi_vif_manager.gui.main_window import MainWindow


def _window_with_manager(qapp) -> MainWindow:
    w = MainWindow()
    w._manager = MagicMock()
    w._manager.get_interface_statuses.return_value = {"lan": {"up": True, "ip": "192.168.1.1"}}
    return w


def test_apply_blocked_when_capture_running(qapp):
    w = _window_with_manager(qapp)
    w._capture_workers = {"mon0": MagicMock()}
    w._on_apply_lan_ip("192.168.2.1")
    assert w._lan_ip_worker is None
    w._manager.set_lan_ip.assert_not_called()


def test_apply_blocked_when_simulation_running(qapp):
    w = _window_with_manager(qapp)
    w._sim_running = True
    w._on_apply_lan_ip("192.168.2.1")
    assert w._lan_ip_worker is None


def test_apply_blocked_when_vif_op_in_progress(qapp):
    w = _window_with_manager(qapp)
    w._vif_operation_in_progress = True
    w._on_apply_lan_ip("192.168.2.1")
    assert w._lan_ip_worker is None


def test_apply_rejects_ip_equal_to_current(qapp):
    w = _window_with_manager(qapp)
    w._on_apply_lan_ip("192.168.1.1")  # 与当前相同
    assert w._lan_ip_worker is None
    w._manager.set_lan_ip.assert_not_called()


def test_apply_rejects_invalid_ip(qapp):
    w = _window_with_manager(qapp)
    w._on_apply_lan_ip("not-an-ip")
    assert w._lan_ip_worker is None
```

注意：所有测试只走**拒绝路径**，不启动 worker、不开线程；`MainWindow.__init__` 不触网（连接才发网络请求）。

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_connection_bar.py tests/test_main_window.py -v`
Expected: FAIL（`set_host` 缺失；`_on_apply_lan_ip` 缺失或 `_lan_ip_worker` 缺失）

- [ ] **Step 3: 实现**

按 Interfaces 逐项实现，要点（信号连接与流程逻辑，签名已定）：

1. **`connection_bar.py`**：`set_host` 一行 `setText`。
2. **`main_window.py` `__init__`**：`self._sim_running = False`、`self._lan_ip_worker = None`、`self._pending_lan_ip = ""`；连接 `self._system_panel.lan_ip_apply_requested.connect(self._on_apply_lan_ip)`；补 `ChangeLanIpWorker` 到现有 workers 导入。
3. **`_on_apply_lan_ip(self, new_ip: str) -> None`**，守卫顺序：
   - `not self._manager` → return；
   - `self._capture_workers or self._sim_running or self._vif_operation_in_progress` → `log(tr("lan_ip_busy"), "WARN")` 并 return；
   - `current = self._manager.get_interface_statuses().get("lan", {}).get("ip", "")`，`validate_lan_ip(new_ip, current)`，`ValueError` → `log(str(e), "WARN")` 并 return；
   - 通过后：`self._pending_lan_ip = new_ip`；`self._stop_polling()`；`self._system_panel.set_lan_ip_enabled(False)`；`self._conn_bar.setEnabled(False)`；构造 `ChangeLanIpWorker(self._manager, self._conn_bar.get_host(), self._conn_bar.get_username(), self._conn_bar.get_password(), new_ip, self)`；`log` → `self._log_panel.log`，`success` → `_on_lan_ip_success`，`error` → `_on_lan_ip_error`；`start()`。
4. **`_on_lan_ip_success(self, manager, radios) -> None`**：`self._conn_bar.set_host(self._pending_lan_ip)`；`log(tr("lan_ip_success", ip=self._pending_lan_ip))`；`self._system_panel.set_lan_ip_enabled(True)`；然后直接调用现有 `self._on_connected(manager, radios)`（它会 `set_connected(True)`、重启轮询、刷新系统信息——含新 LAN IP 的展示）。
5. **`_on_lan_ip_error(self, stage: str, detail: str) -> None`**：`self._system_panel.set_lan_ip_enabled(True)`；`self._conn_bar.setEnabled(True)`；调用现有 `self._on_disconnect()` 清理为未连接状态（写入失败时设备仍在旧地址，但按设计统一回到未连接，用户点连接即可）；按 stage 选键：`"write"` → `log(tr("lan_ip_write_error", error=detail), "ERROR")`，否则 → `log(tr("lan_ip_reconnect_error", ip=self._pending_lan_ip, error=detail), "ERROR")`。
6. **状态开关**：`_on_connected` 追加 `self._system_panel.set_lan_ip_enabled(True)`；`_on_disconnect` 追加 `self._system_panel.set_lan_ip_enabled(False)`；`_on_start_simulation` 置 `self._sim_running = True`，`_on_simulation_completed` 置 `False`。
7. **`_refresh_system_info`**：追加 try 块——`get_interface_statuses()` 取 `lan` 的 `ip`，非空则 `self._system_panel.update_lan_ip(ip)`；异常静默（与该方法现有风格一致）。
8. **`i18n.py`**：追加 4 个新键（en+zh 齐全）。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_connection_bar.py tests/test_main_window.py -v`
Expected: 6 passed

- [ ] **Step 5: 全量回归 + Lint**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/ && python -m ruff format --check src/ tests/`
Expected: 全部 passed，无违规（若 `pyright` 可用：`python -m pyright`，期望 0 errors）

- [ ] **Step 6: GUI 冒烟（无需真机）**

Run:
```powershell
python -c "from PySide6.QtWidgets import QApplication; from bpi_vif_manager.gui.main_window import MainWindow; app=QApplication([]); w=MainWindow(); w.show(); print('OK', w.windowTitle())"
```
Expected: 输出 `OK BPi VIF Manager`，无异常（窗口构建含新的 LAN 组）

- [ ] **Step 7: 提交**

```bash
git add src/bpi_vif_manager/gui/connection_bar.py src/bpi_vif_manager/gui/main_window.py src/bpi_vif_manager/gui/i18n.py tests/test_connection_bar.py tests/test_main_window.py
git commit -m "feat: LAN IP change with guards and auto-reconnect wiring"
```

---

## 手动验证清单（需真机 BPi，无法自动化）

按设计文档"测试"一节，合并到真机验收时执行；无法执行时标记 deferred 并在 commit message 或 PR 说明中注明（与项目 Task 14 的处理方式一致）：

1. 默认地址 `192.168.1.1` 登录 → 系统信息页显示当前 LAN IP。
2. 改为 `192.168.2.1` → 日志依次出现写入/重载/等待/成功 → 连接栏地址自动变为 `192.168.2.1`，状态恢复在线。
3. 改回 `192.168.1.1` → 同样自动重连成功（验证可逆）。
4. 抓包运行中点击应用 → 被拒绝并有 busy 日志，抓包不受影响。
5. 输入非法 IP（`1.2.3`、空、与当前相同）→ 被拒绝，设备无任何变化。
6. 断网状态下点击应用 → 90s 后出现 reconnect 错误及人工补救提示。
