# 虚拟有线客户端 (Virtual Wired Clients) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增「虚拟有线客户端」标签页，经 BPi 的 eth1 (WAN 口) 用 macvlan 批量创建可被路由器正常识别的虚拟有线终端，支持按 VLAN 分流，含状态监控与完整可复原的生命周期。

**Architecture:** 设备端走无线 VIF 同构路线：macvlan/8021q 链路 + netifd UCI 网络接口（proto dhcp）+ 防火墙 zone 隔离；`WiredManager` 负责 UCI schema、wan 抑制标记复原、双源状态推导（`network.device` carrier + 接口 dump 的 IP）。GUI 新增 `WiredPanel` + 三个 QThread worker（创建/删除/轮询），MainWindow 负责守卫、发现/自愈与退出清理。

**Tech Stack:** Python 3.12 / PySide6 (QThread+Signal)、ubus JSON-RPC（`uci`/`rc.init`/`network.device`/`network.interface`）、标准库。无新依赖。

**Spec:** `docs/superpowers/specs/2026-11-04-wired-clients-design.md`（批准稿，含 §5.1 UCI schema）

## Global Constraints

- **非侵入定义**（spec §2）：①不改变 BPi 系统固件；②工具下发的任何修改可复原——正常退出复原 + 异常后下次连接自愈。apk 安装为唯一例外。
- **数量不设人为上限**（spec §7.3）：可创建数量由硬件/内核决定，与无线每 radio 19 个无关；设备端拒绝逐条报告。
- UCI 命名（spec §5.1，逐字段）：device 节 `wclN_dev`（`name 'wclN'`、`type 'macvlan'`、`ifname 'eth1'` 或 `'eth1.<vid>'`、`mode 'private'`、`macaddr`）、interface 节 `wclN_net`（`proto 'dhcp'`、`device 'wclN'`）、firewall zone `wclN_zone`（`name 'wclN'`、`network 'wclN_net'`、`input 'REJECT'`、`output 'ACCEPT'`、`forward 'REJECT'`）、VLAN 节 `eth1_<vid>`（`name 'eth1.<vid>'`、`type '8021q'`、`ifname 'eth1'`、`vid '<vid>'`）、标记节 `wcl_meta 'meta'`（逐接口触碰标记 `wan_disabled_by_tool '1'` / `wan6_disabled_by_tool '1'`，各选项仅当该接口原为启用且被本工具禁用时写入；复原仅恢复被标记的接口并删除标记节）。
- VLAN ID 范围 1–4094；留空 = untagged。MAC 为随机本地管理地址（`02:` 前缀 + 5 随机字节）。
- 配置生效：`rc.init` ubus 调用 `{"name": "network", "action": "reload"}` + `{"name": "firewall", "action": "reload"}`（增量下发，lan 不受影响）。字段名与 init 动作若真机不符，以真机为准并回改 spec（spec §7.2）。
- 状态三态（spec §5.3）：`carrier=false` → disconnect；`carrier=true` 且有 IP → online；`carrier=true` 无 IP → offline。载波源 = `network.device status {"name": "wclN"}` 的 `carrier`；IP 源 = `network.interface dump` 的 `wclN_net`。
- 所有用户可见字符串走 `tr()`，i18n 新键 zh/en 齐全。测试命令：`python -m pytest`（本机无 uv）；lint：`python -m ruff check src/ tests/`、`python -m ruff format --check src/ tests/`。
- 每任务以 `git commit` 结束。

## Review Focus

以下失败模式没有被常规路径覆盖，最可能咬人；每条钉到所属任务的测试：

1. **VLAN 非法/边界输入**（0、4095、文字）→ 拒绝且设备零写入。钉在 Task 6：`test_create_wired_rejects_invalid_vlan`。
2. **VLAN 子接口引用计数**：同 VID 多客户端删到只剩一个之前不得回收 `eth1_<vid>`。钉在 Task 1：`test_delete_keeps_vlan_device_until_last`。
3. **wan 复原完整性**：用户自禁的 wan 不能被恢复；崩溃/重启后"无残留但有标记"须自愈还原。钉在 Task 2：`test_suppress_skips_user_disabled_wan`、`test_restore_self_heals`。
4. **创建中途设备拒绝**（内核/netifd 报错）→ 该条失败如实报告、后续继续，不半途静默。钉在 Task 4：`test_create_continues_after_per_client_failure`。
5. **无载波 vs 无 IP 的状态区分**（拔线应显示 disconnect 而非 offline）。钉在 Task 3：`test_no_carrier_is_disconnect`。

## 文件结构

| 文件 | 职责 | 动作 |
|------|------|------|
| `src/bpi_vif_manager/models.py` | `WiredClientStatus` 数据类 | 修改 |
| `src/bpi_vif_manager/wired_manager.py` | UCI schema / wan 标记 / 双源状态 | 新建 |
| `src/bpi_vif_manager/gui/wired_panel.py` | 有线客户端面板 | 新建 |
| `src/bpi_vif_manager/gui/workers.py` | 创建/删除/轮询 worker | 修改 |
| `src/bpi_vif_manager/gui/main_window.py` | 标签页、守卫、发现/自愈、清理 | 修改 |
| `src/bpi_vif_manager/gui/i18n.py` | 新翻译键 | 修改 |
| `src/bpi_vif_manager/wireless_manager.py` | 暴露 `client` 属性（供 WiredManager 复用会话） | 修改 |
| `tests/test_wired_manager.py` | Task 1–3 测试 | 新建 |
| `tests/test_wired_workers.py` | Task 4 测试 | 新建 |
| `tests/test_wired_panel.py` | Task 5 测试 | 新建 |
| `tests/test_main_window.py` | Task 6 测试（追加） | 修改 |

---

### Task 1: `WiredClientStatus` + `WiredManager` UCI schema（创建/删除/发现）

**Files:**
- Modify: `src/bpi_vif_manager/models.py`
- Create: `src/bpi_vif_manager/wired_manager.py`
- Test: `tests/test_wired_manager.py`

**Interfaces:**
- Consumes: `UbusClient.uci_add(config, type_, name, values) -> str`、`uci_set(config, section, values) -> bool`、`uci_delete(config, section, option=None) -> bool`、`uci_commit(config) -> bool`、`call(obj, method, params)`（现有，见 `ubus_client.py`）
- Produces（后续任务依赖）:

```python
@dataclass
class WiredClientStatus:
    index: int
    macaddr: str
    vlan_id: int | None
    ip_address: str = ""
    state: str = "disconnect"  # online | offline | disconnect

class WiredManager:
    def __init__(self, client: UbusClient) -> None
    def create_client(self, index: int, vlan_id: int | None, macaddr: str) -> None
        # 仅暂存 UCI（不 commit）：wcl{N}_dev + wcl{N}_net + wcl{N}_zone；
        # vlan_id 非空且该 VID 尚无 eth1_<vid> 节时先建 8021q 节
    def delete_client(self, index: int) -> None
        # 删三节；vlan 引用计数归零才删 eth1_<vid>
    def apply(self) -> None
        # uci_commit("network") + uci_commit("firewall")；
        # call("rc","init",{"name":"network","action":"reload"}) 与 firewall reload
    def discover_existing(self) -> dict[int, dict]
        # 从 uci get network 解析 .name 前缀 "wcl" 的 device 节：
        # {index: {"macaddr": str, "vlan_id": int | None}}（ifname 'eth1.<vid>' → vid）
```

- [ ] **Step 1: 写失败测试**

新建 `tests/test_wired_manager.py`（mock client 用 `MagicMock`，`call` 返回 `{"values": {...}}` 形状）：

```python
def test_create_client_writes_schema_without_vlan():
    client = MagicMock()
    wm = WiredManager(client)
    wm.create_client(0, None, "02:11:22:33:44:55")
    client.uci_add.assert_any_call("network", "device", "wcl0_dev", {
        "name": "wcl0", "type": "macvlan", "ifname": "eth1",
        "mode": "private", "macaddr": "02:11:22:33:44:55",
    })
    client.uci_add.assert_any_call("network", "interface", "wcl0_net",
                                   {"proto": "dhcp", "device": "wcl0"})
    client.uci_add.assert_any_call("firewall", "zone", "wcl0_zone", {
        "name": "wcl0", "network": "wcl0_net",
        "input": "REJECT", "output": "ACCEPT", "forward": "REJECT",
    })
    client.uci_commit.assert_not_called()


def test_create_client_vlan_shares_vlan_device():
    client = MagicMock()

    def uci_add(config, type_, name, values=None):
        return name

    client.uci_add.side_effect = uci_add
    wm = WiredManager(client)
    wm.create_client(0, 100, "02:11:22:33:44:55")
    wm.create_client(1, 100, "02:11:22:33:44:66")
    vlan_calls = [c for c in client.uci_add.call_args_list
                  if c.args[2] == "eth1_100"]
    assert len(vlan_calls) == 1
    assert vlan_calls[0].args[3] == {
        "name": "eth1.100", "type": "8021q", "ifname": "eth1", "vid": "100",
    }
    first_dev = [c for c in client.uci_add.call_args_list
                 if c.args[2] == "wcl0_dev"][0]
    assert first_dev.args[3]["ifname"] == "eth1.100"


def test_delete_keeps_vlan_device_until_last():
    client = MagicMock()
    client.call.return_value = {"values": {
        "wcl0_dev": {".type": "device", ".name": "wcl0_dev",
                     "name": "wcl0", "type": "macvlan",
                     "ifname": "eth1.100", "mode": "private",
                     "macaddr": "02:11:22:33:44:55"},
        "wcl1_dev": {".type": "device", ".name": "wcl1_dev",
                     "name": "wcl1", "type": "macvlan",
                     "ifname": "eth1.100", "mode": "private",
                     "macaddr": "02:11:22:33:44:66"},
    }}
    wm = WiredManager(client)
    wm.delete_client(0)
    deleted = [c.args[1] for c in client.uci_delete.call_args_list]
    assert "eth1_100" not in deleted
    assert "wcl0_dev" in deleted and "wcl0_net" in deleted and "wcl0_zone" in deleted
    wm.delete_client(1)
    deleted = [c.args[1] for c in client.uci_delete.call_args_list]
    assert "eth1_100" in deleted


def test_discover_existing_parses_network_config():
    client = MagicMock()
    client.call.return_value = {"values": {
        "wcl0_dev": {".type": "device", ".name": "wcl0_dev", "name": "wcl0",
                     "type": "macvlan", "ifname": "eth1",
                     "macaddr": "02:11:22:33:44:55"},
        "wcl3_dev": {".type": "device", ".name": "wcl3_dev", "name": "wcl3",
                     "type": "macvlan", "ifname": "eth1.100",
                     "macaddr": "02:11:22:33:44:66"},
        "lan": {".type": "interface", ".name": "lan"},
    }}
    wm = WiredManager(client)
    assert wm.discover_existing() == {
        0: {"macaddr": "02:11:22:33:44:55", "vlan_id": None},
        3: {"macaddr": "02:11:22:33:44:66", "vlan_id": 100},
    }


def test_apply_commits_and_reloads():
    client = MagicMock()
    wm = WiredManager(client)
    wm.apply()
    client.uci_commit.assert_any_call("network")
    client.uci_commit.assert_any_call("firewall")
    client.call.assert_any_call("rc", "init", {"name": "network", "action": "reload"})
    client.call.assert_any_call("rc", "init", {"name": "firewall", "action": "reload"})
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_wired_manager.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'bpi_vif_manager.wired_manager'`

- [ ] **Step 3: 实现 `WiredClientStatus` 与 `WiredManager`**

`models.py` 追加 `WiredClientStatus`（字段如 Interfaces）。`wired_manager.py` 新建，按 Interfaces 与 spec §5.1 schema 实现五个方法。要点：`delete_client` 内部先 `discover_existing()` 数同 VID 的剩余引用（不计自己）再决定是否删 `eth1_<vid>`；`discover_existing` 解析 `call("uci", "get", {"config": "network"})` 的 `values` 字典，认 `.name` 以 `wcl` 开头且 `.type == "device"` 且值含 `type: "macvlan"` 的节，索引取 `wcl(\d+)_dev`，`ifname == "eth1.<vid>"` 解析 vlan_id。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_wired_manager.py -v`
Expected: 5 passed

- [ ] **Step 5: 全量回归 + Lint + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/`
Expected: 全部 passed，无违规

```bash
git add src/bpi_vif_manager/models.py src/bpi_vif_manager/wired_manager.py tests/test_wired_manager.py
git commit -m "feat: WiredManager UCI schema for virtual wired clients"
```

---

### Task 2: wan 抑制与标记复原（ensure/restore/自愈）

**Files:**
- Modify: `src/bpi_vif_manager/wired_manager.py`
- Test: `tests/test_wired_manager.py`（追加）

**Interfaces:**
- Consumes: Task 1 的 `WiredManager`
- Produces:
  - `ensure_wan_suppressed(self) -> None` — 若标记节已存在则 no-op；若 `network.wan` 当前为启用（`disabled != "1"`）则 `uci_set("network","wan",{"disabled":"1"})` + `uci_add("network","wcl_meta","meta",{"wan_disabled_by_tool":"1"})` + commit network + `rc.init network reload`；**wan 已被禁用（用户自禁）→ 一律不碰、不打标记**。`wan6` 同步置 `disabled '1'`（仅当我们自己动手时）。
  - `restore_wan_if_ours(self) -> bool` — 标记存在 → `uci_set("network","wan",{"disabled":"0"})`、`uci_set("network","wan6",{"disabled":"0"})`、`uci_delete("network","meta")` + commit + reload → 返回 True；无标记 → 返回 False 且零写入。
  - `cleanup_all(self) -> None` — `discover_existing()` 全部删除 + `restore_wan_if_ours()` + `apply()`（Task 4/6 使用）。

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_wired_manager.py`：

```python
def test_suppress_disables_wan_and_marks():
    client = MagicMock()
    client.call.return_value = {"values": {}}
    wm = WiredManager(client)
    wm.ensure_wan_suppressed()
    client.uci_set.assert_any_call("network", "wan", {"disabled": "1"})
    client.uci_set.assert_any_call("network", "wan6", {"disabled": "1"})
    client.uci_add.assert_any_call("network", "wcl_meta", "meta",
                                   {"wan_disabled_by_tool": "1"})
    client.uci_commit.assert_any_call("network")


def test_suppress_skips_user_disabled_wan():
    client = MagicMock()
    values = {"wan": {".type": "interface", ".name": "wan", "disabled": "1"}}
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    wm.ensure_wan_suppressed()
    client.uci_set.assert_not_called()
    client.uci_add.assert_not_called()


def test_suppress_is_idempotent_with_marker():
    client = MagicMock()
    values = {"meta": {".type": "wcl_meta", ".name": "meta",
                       "wan_disabled_by_tool": "1"},
              "wan": {".type": "interface", ".name": "wan", "disabled": "1"}}
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    wm.ensure_wan_suppressed()
    client.uci_set.assert_not_called()


def test_restore_self_heals():
    client = MagicMock()
    values = {"meta": {".type": "wcl_meta", ".name": "meta",
                       "wan_disabled_by_tool": "1"}}
    client.call.return_value = {"values": values}
    wm = WiredManager(client)
    assert wm.restore_wan_if_ours() is True
    client.uci_set.assert_any_call("network", "wan", {"disabled": "0"})
    client.uci_set.assert_any_call("network", "wan6", {"disabled": "0"})
    client.uci_delete.assert_any_call("network", "meta")
    client.uci_commit.assert_any_call("network")


def test_restore_without_marker_touches_nothing():
    client = MagicMock()
    client.call.return_value = {"values": {}}
    wm = WiredManager(client)
    assert wm.restore_wan_if_ours() is False
    client.uci_set.assert_not_called()
    client.uci_delete.assert_not_called()
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_wired_manager.py -v`
Expected: 新增 5 项 FAIL（`AttributeError: ... no attribute 'ensure_wan_suppressed'`），Task 1 的 5 项保持通过

- [ ] **Step 3: 实现三个方法**

按 Interfaces 实现；`_get_network_values()` 私有方法复用（`call("uci","get",{"config":"network"})` → `values`），供 ensure/restore/discover 共用。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_wired_manager.py -v`
Expected: 10 passed

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/`
Expected: 全部 passed

```bash
git add src/bpi_vif_manager/wired_manager.py tests/test_wired_manager.py
git commit -m "feat: revertible wan suppression with marker-based restore"
```

---

### Task 3: `get_client_statuses` 双源三态

**Files:**
- Modify: `src/bpi_vif_manager/wired_manager.py`
- Test: `tests/test_wired_manager.py`（追加）

**Interfaces:**
- Consumes: Task 1/2；`call("network.device", "status", {"name": "wclN"})` → 含 `carrier`；`call("network.interface", "dump", {})` → `{"interface": [{"interface": "wclN_net", "ipv4-address": [{"address": ...}]}]}`
- Produces: `get_client_statuses(self) -> list[WiredClientStatus]` — 自发现（`discover_existing()`）后逐客户端取 carrier 与 IP，按 spec §5.3 映射；`carrier` 查询异常/设备缺失 → `disconnect`。

- [ ] **Step 1: 写失败测试**

```python
def _status_client(values, devices, dump):
    client = MagicMock()

    def call(obj, method, params=None):
        if obj == "uci":
            return {"values": values}
        if obj == "network.device":
            return devices[params["name"]]
        if obj == "network.interface":
            return dump
        raise AssertionError(f"unexpected {obj}.{method}")

    client.call.side_effect = call
    return client


_DISCOVER = {"wcl0_dev": {".type": "device", ".name": "wcl0_dev", "name": "wcl0",
                          "type": "macvlan", "ifname": "eth1",
                          "macaddr": "02:11:22:33:44:55"},
             "wcl1_dev": {".type": "device", ".name": "wcl1_dev", "name": "wcl1",
                          "type": "macvlan", "ifname": "eth1",
                          "macaddr": "02:11:22:33:44:66"}}


def test_no_carrier_is_disconnect():
    client = _status_client(
        _DISCOVER,
        {"wcl0": {"carrier": False}, "wcl1": {"carrier": True}},
        {"interface": [
            {"interface": "wcl1_net", "ipv4-address": [{"address": "192.168.1.9"}]},
        ]},
    )
    wm = WiredManager(client)
    states = {s.index: s for s in wm.get_client_statuses()}
    assert states[0].state == "disconnect"
    assert states[0].ip_address == ""


def test_carrier_with_and_without_ip():
    client = _status_client(
        _DISCOVER,
        {"wcl0": {"carrier": True}, "wcl1": {"carrier": True}},
        {"interface": [
            {"interface": "wcl0_net", "ipv4-address": [{"address": "192.168.1.8"}]},
            {"interface": "wcl1_net", "ipv4-address": []},
        ]},
    )
    wm = WiredManager(client)
    states = {s.index: s for s in wm.get_client_statuses()}
    assert states[0].state == "online" and states[0].ip_address == "192.168.1.8"
    assert states[1].state == "offline" and states[1].ip_address == ""


def test_missing_device_is_disconnect():
    client = _status_client(
        _DISCOVER, {"wcl0": {"carrier": True}},
        {"interface": []},
    )
    wm = WiredManager(client)
    states = {s.index: s for s in wm.get_client_statuses()}
    assert states[1].state == "disconnect"
    assert states[0].state == "offline"  # carrier up, no ip in dump
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_wired_manager.py -v`
Expected: 新增 3 项 FAIL（`AttributeError: ... no attribute 'get_client_statuses'`）

- [ ] **Step 3: 实现 `get_client_statuses`**

按 Interfaces 与 spec §5.3 映射实现；`vlan_id`/`macaddr` 来自 `discover_existing()`。`network.device` 的 `call` 抛异常按 `carrier=False` 处理。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_wired_manager.py -v`
Expected: 13 passed

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/`
Expected: 全部 passed

```bash
git add src/bpi_vif_manager/wired_manager.py tests/test_wired_manager.py
git commit -m "feat: tri-state wired client status from carrier + IP dual source"
```

---

### Task 4: 创建/删除/轮询三个 worker

**Files:**
- Modify: `src/bpi_vif_manager/gui/workers.py`
- Test: `tests/test_wired_workers.py`

**Interfaces:**
- Consumes: Task 1–3 的 `WiredManager`
- Produces:

```python
class CreateWiredClientsWorker(QThread):
    log = Signal(str, str)      # message, level ("INFO"/"WARN"/"ERROR")
    completed = Signal(int, int)  # ok, total
    def __init__(self, manager: WiredManager, count: int, vlan_id: int | None, parent=None,
                 dhcp_timeout_s: float = 30, dhcp_poll_s: float = 2)
    # run(): ensure_wan_suppressed()；start = max(discover_existing())+1（无则 0）；
    # 逐个 i in range(count)：随机 LAA MAC（"02:" + 5 个 0-255 随机字节，两位小写 hex）；
    # create_client(start+i, vlan_id, mac) + apply()；
    # 等待该客户端 IP：每 2s 查 get_client_statuses，30s 超时；
    # 成功 log "VIF" 式逐条 INFO（含 MAC/IP 或 offline 结果）；
    # 单条 create_client/apply 抛异常 → log ERROR 该条失败并**继续**下一条

class DeleteWiredClientsWorker(QThread):
    log = Signal(str, str)
    completed = Signal()
    def __init__(self, manager: WiredManager, indices: list[int], parent=None)
    # run(): 逐个 delete_client(idx)（单条异常 log ERROR 继续）+ 末尾 apply()

class WiredPollWorker(QThread):
    statuses = Signal(list)     # list[WiredClientStatus]
    def __init__(self, manager: WiredManager, parent=None)
    # 与 StatusPollWorker 同构：interval_s: float = 10、set_interval()、
    # wake()（threading.Event，run() 循环顶部 clear、底部 wait(interval_s)）
```

- [ ] **Step 1: 写失败测试**

新建 `tests/test_wired_workers.py`（monkeypatch `time.sleep` 无扰动：等待逻辑用 `WiredManager.get_client_statuses` 的 MagicMock 序列；worker 直接调 `run()`）：

```python
def test_create_worker_creates_and_waits_for_ip(monkeypatch):
    manager = MagicMock()
    manager.discover_existing.return_value = {}
    st_online = MagicMock(index=0, ip_address="192.168.1.9", macaddr="02:aa", state="online")
    manager.get_client_statuses.side_effect = [[], [st_online]]
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    worker = CreateWiredClientsWorker(manager, 1, None, parent=None)
    logs, done = [], []
    worker.log.connect(lambda m, l: logs.append((m, l)))
    worker.completed.connect(lambda ok, total: done.append((ok, total)))
    worker.run()
    manager.ensure_wan_suppressed.assert_called_once()
    manager.create_client.assert_called_once()
    assert manager.create_client.call_args.args[0] == 0
    assert manager.create_client.call_args.args[1] is None
    assert manager.create_client.call_args.args[2].startswith("02:")
    assert manager.apply.called
    assert done == [(1, 1)]


def test_create_continues_after_per_client_failure(monkeypatch):
    manager = MagicMock()
    manager.discover_existing.return_value = {}
    manager.create_client.side_effect = [RuntimeError("netifd rejected"), None]
    st = MagicMock(index=1, ip_address="192.168.1.9", macaddr="02:aa", state="online")
    manager.get_client_statuses.return_value = [st]
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    worker = CreateWiredClientsWorker(manager, 2, 100, parent=None)
    logs, done = [], []
    worker.log.connect(lambda m, l: logs.append((m, l)))
    worker.completed.connect(lambda ok, total: done.append((ok, total)))
    worker.run()
    assert manager.create_client.call_count == 2
    assert any(l == "ERROR" for _, l in logs)
    assert done == [(1, 2)]


def test_create_dhcp_timeout_logs_offline(monkeypatch):
    manager = MagicMock()
    manager.discover_existing.return_value = {}
    manager.get_client_statuses.return_value = []
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    worker = CreateWiredClientsWorker(manager, 1, None, parent=None)
    logs, done = [], []
    worker.log.connect(lambda m, l: logs.append((m, l)))
    worker.completed.connect(lambda ok, total: done.append((ok, total)))
    worker.run()
    assert any("offline" in m.lower() or "no ip" in m.lower() for m, _ in logs)
    assert done == [(0, 1)]


def test_delete_worker_deletes_and_applies():
    manager = MagicMock()
    worker = DeleteWiredClientsWorker(manager, [0, 3], parent=None)
    done = []
    worker.completed.connect(lambda: done.append(True))
    worker.run()
    assert [c.args[0] for c in manager.delete_client.call_args_list] == [0, 3]
    manager.apply.assert_called_once()
    assert done == [True]


def test_wired_poll_defaults_and_wake():
    worker = WiredPollWorker(MagicMock(), None)
    assert worker.interval_s == 10
    worker._wake_event.clear()
    worker.wake()
    assert worker._wake_event.is_set()
```

注：等待循环用模块级 `time.sleep`（测试 monkeypatch 之）；等待条件 = `get_client_statuses()` 中存在 `s.index == 当前索引` 且 `s.ip_address` 非空；超时记 offline。

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_wired_workers.py -v`
Expected: FAIL，`ImportError: cannot import name 'CreateWiredClientsWorker'`

- [ ] **Step 3: 实现三个 worker**

按 Interfaces 实现，放 `workers.py` 末尾；`import time`、`import random` 顶部补齐。`WiredPollWorker` 逐行对照现有 `StatusPollWorker` 的 wake/interval 模式。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_wired_workers.py -v`
Expected: 5 passed

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/`
Expected: 全部 passed

```bash
git add src/bpi_vif_manager/gui/workers.py tests/test_wired_workers.py
git commit -m "feat: wired client create/delete/poll workers"
```

---

### Task 5: `WiredPanel` 面板 + i18n

**Files:**
- Create: `src/bpi_vif_manager/gui/wired_panel.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`
- Test: `tests/test_wired_panel.py`

**Interfaces:**
- Consumes: `WiredClientStatus`（Task 1）、`tr(key, **kwargs)`
- Produces:

```python
class WiredPanel(QWidget):
    create_requested = Signal(int, str)   # count, VLAN 原文（校验在 MainWindow）
    delete_requested = Signal(int)        # index
    delete_all_requested = Signal()
    refresh_requested = Signal()
    interval_changed = Signal(int)        # 秒
    def update_clients(self, statuses: list[WiredClientStatus]) -> None
    def set_enabled(self, enabled: bool) -> None   # 创建/删除按钮随连接态开关
```

布局（外层 QScrollArea + `widgetResizable`，沿用 SystemPanel 防压缩模式）：创建区（`QSpinBox` 数量 1–999、`QLineEdit` VLAN 可选（placeholder 提示 1–4094 或留空）、创建按钮 tr("wired_create_btn")）+ 表格 4 列（tr("client_mac") / tr("wired_vlan_col") / tr("client_ip") / tr("client_status")，复用 client_panel 的三态着色逻辑）+ 按钮行（tr("delete_selected") / tr("delete_all") / tr("refresh")）+ 刷新间隔 spin（2–300 默认 10，suffix " s"）。

i18n 新键（en/zh）：`tab_wired`（Virtual Wired Clients / 虚拟有线客户端）、`wired_group`（Virtual Wired Clients / 虚拟有线客户端）、`wired_count`（Count: / 数量:）、`wired_vlan`（VLAN ID (optional): / VLAN ID（可选）:）、`wired_vlan_col`（VLAN / VLAN）、`wired_create_btn`（Create Wired Clients / 创建有线客户端）、`wired_vlan_invalid`（VLAN ID must be 1-4094 or empty / VLAN ID 须为 1–4094 的整数或留空）、`wired_no_clients`（No wired clients on the device. / 设备上没有虚拟有线客户端。）、`wired_refreshed`（Wired client list refreshed: {count}. / 有线客户端列表已刷新：共 {count} 个。）、`wired_created_done`（Created {ok}/{total} wired clients. / 创建完成：成功 {ok}/{total} 个。）、`cleanup_wired`（Cleaning up wired clients... / 正在清理虚拟有线客户端...）。

- [ ] **Step 1: 写失败测试**

新建 `tests/test_wired_panel.py`（qapp fixture 已有）：

```python
def test_wired_panel_signals_and_defaults(qapp):
    panel = WiredPanel()
    assert panel._interval_spin.value() == 10
    got = []
    panel.create_requested.connect(lambda c, v: got.append(("create", c, v)))
    panel.delete_requested.connect(lambda i: got.append(("del", i)))
    panel.delete_all_requested.connect(lambda: got.append(("del_all",)))
    panel.refresh_requested.connect(lambda: got.append(("refresh",)))
    panel._count_spin.setValue(5)
    panel._vlan_input.setText("100")
    panel._create_btn.click()
    panel._refresh_btn.click()
    panel._delete_all_btn.click()
    assert ("create", 5, "100") in got and ("refresh",) in got and ("del_all",) in got


def test_wired_panel_update_clients_renders(qapp):
    from bpi_vif_manager.models import WiredClientStatus

    panel = WiredPanel()
    panel.update_clients([
        WiredClientStatus(0, "02:aa", None, "192.168.1.8", "online"),
        WiredClientStatus(1, "02:bb", 100, "", "disconnect"),
    ])
    assert panel._table.rowCount() == 2
    assert panel._table.item(0, 2).text() == "192.168.1.8"
    assert panel._table.item(1, 1).text() == "100"


def test_wired_panel_disabled_until_connected(qapp):
    panel = WiredPanel()
    assert not panel._create_btn.isEnabled()
    panel.set_enabled(True)
    assert panel._create_btn.isEnabled()
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_wired_panel.py -v`
Expected: FAIL，`NameError/ModuleNotFoundError: WiredPanel`

- [ ] **Step 3: 实现 `WiredPanel` 与 i18n 键**

按 Interfaces 与布局说明实现；三态着色常量抄 `client_panel.py` 的 `_GREEN/_ORANGE/_RED` 用法。i18n 键全部补齐 en/zh。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_wired_panel.py -v`
Expected: 3 passed

- [ ] **Step 5: 全量回归 + Lint + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/ && python -m ruff format --check src/ tests/`
Expected: 全部 passed，无违规

```bash
git add src/bpi_vif_manager/gui/wired_panel.py src/bpi_vif_manager/gui/i18n.py tests/test_wired_panel.py
git commit -m "feat: wired clients panel with count/VLAN creation and status table"
```

---

### Task 6: MainWindow 接线（标签页/守卫/发现自愈/清理）+ `WirelessManager.client`

**Files:**
- Modify: `src/bpi_vif_manager/gui/main_window.py`、`src/bpi_vif_manager/wireless_manager.py`
- Test: `tests/test_main_window.py`（追加）

**Interfaces:**
- Consumes: Task 1–5 全部产出；`_CleanupWorker`（main_window 内现有）、`_lan_ip_change_in_progress()` 模式
- Produces:
  - `WirelessManager.client -> UbusClient`（只读属性，一行）
  - MainWindow 新状态：`self._wired_manager: WiredManager | None`、`self._wired_poll_worker: WiredPollWorker | None`、`self._wired_interval_s: int = 10`、`self._wired_panel: WiredPanel`
  - 槽：`_on_create_wired(count: int, vlan_text: str)`、`_on_delete_wired(index: int)`、`_on_delete_all_wired()`、`_on_refresh_wired()`、`_on_wired_statuses(statuses: list)`、`_on_wired_interval_changed(seconds: int)`、`_on_wired_created()`、`_on_wired_deleted()`
  - 标签页：`addTab(wired_panel, tr("tab_wired"))` 在 `tab_scan_create` 之后（索引 2）；语言切换重绘覆盖
  - `_CleanupWorker(manager, wired_manager=None)`：run() 中 `cleanup_all_vifs()` 后若有 wired_manager 则 `wired_manager.cleanup_all()`

行为要点：
- `_on_create_wired`：守卫顺序 = `not self._manager` → return；`self._lan_ip_worker` → log `tr("lan_change_busy_op")` WARN return；VLAN 校验（空 → None；`int()` 且 1–4094 否则 log `tr("wired_vlan_invalid")` WARN return）；然后 `set_enabled(False)`、起 `CreateWiredClientsWorker`（completed → `_on_wired_created`：`set_enabled(True)`、log `tr("wired_created_done", ok, total)`——ok/total 由 worker 的 log 聚合改为 completed(bool,int,int) 三参更准：**completed = Signal(int, int)` (ok, total)**，MainWindow 记日志）。
- `_on_connected` 追加：`self._wired_manager = WiredManager(manager.client)`；`self._wired_manager.restore_wan_if_ours()`（自愈）；`existing = self._wired_manager.discover_existing()`；有则起 `WiredPollWorker`（`set_interval(self._wired_interval_s)`、`statuses` → `_on_wired_statuses`）并立即 `update_clients(get_client_statuses())`；无则 `update_clients([])`。
- `_on_disconnect` 追加：停 wired poll、`_wired_manager = None`、`update_clients([])`、`set_enabled(False)`。
- `closeEvent`：`_CleanupWorker` 传入 wired_manager（LAN 变更中跳过清理的既有判定照旧——标记自愈兜底）。
- `_on_refresh_wired`：`discover_existing()` + `get_client_statuses()` → `update_clients` + log `tr("wired_refreshed", count=n)`；`not self._wired_manager` 静默 return。
- `_on_wired_interval_changed`：存 `self._wired_interval_s` 并 `set_interval` 到活的 poll worker。

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_main_window.py`（`_window_with_manager` 现有夹具 + monkeypatch `main_window.WiredManager`、`main_window.WiredPollWorker`、`main_window.CreateWiredClientsWorker` 为 MagicMock）：

```python
def test_create_wired_rejects_invalid_vlan(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    monkeypatch.setattr("bpi_vif_manager.gui.main_window.CreateWiredClientsWorker", MagicMock())
    w = _window_with_manager(qapp)
    logs = []
    w._log_panel.log = lambda m, level="INFO": logs.append((m, level))
    w._on_create_wired(3, "70000")
    assert logs == [(tr("wired_vlan_invalid"), "WARN")]
    w._on_create_wired(3, "abc")
    assert logs[-1] == (tr("wired_vlan_invalid"), "WARN")


def test_create_wired_blocked_during_lan_change(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.CreateWiredClientsWorker", cls)
    w = _window_with_manager(qapp)
    logs = []
    w._log_panel.log = lambda m, level="INFO": logs.append((m, level))
    w._lan_ip_worker = MagicMock()
    w._on_create_wired(3, "")
    assert logs == [(tr("lan_change_busy_op"), "WARN")]
    cls.assert_not_called()


def test_create_wired_starts_worker_with_vlan(qapp, monkeypatch):
    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.CreateWiredClientsWorker", cls)
    w = _window_with_manager(qapp)
    w._on_create_wired(4, " 100 ")
    cls.assert_called_once()
    assert cls.call_args.args[1] == 4
    assert cls.call_args.args[2] == 100
    assert not w._wired_panel._create_btn.isEnabled()


def test_connect_discovers_and_self_heals_wired(qapp, monkeypatch):
    wm_cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredManager", wm_cls)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._manager.discover_existing_vifs.return_value = {}  # 无线侧无残留，聚焦有线发现
    w._on_connected(w._manager, [])
    wm_cls.return_value.restore_wan_if_ours.assert_called_once()
    wm_cls.return_value.discover_existing.assert_called_once()


def test_close_cleanup_includes_wired(qapp, monkeypatch):
    cleanup = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {"radio1": [0]}
    w.closeEvent(MagicMock())
    assert cleanup.call_args.args[1] is w._wired_manager
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_main_window.py -v`
Expected: 新增 5 项 FAIL（属性/签名缺失），既有项通过

- [ ] **Step 3: 实现接线**

按 Interfaces 实现；`_on_wired_created` 的日志用 `tr("wired_created_done", ok=..., total=...)`（worker 的 `completed = Signal(int, int)` 即 ok/total，Task 4 已定型）。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_main_window.py tests/test_wired_workers.py -v`
Expected: 全部 passed

- [ ] **Step 5: 全量回归 + Lint + GUI 冒烟 + 提交**

Run: `python -m pytest tests/ -v && python -m ruff check src/ tests/ && python -m ruff format --check src/ tests/`
Expected: 全部 passed，无违规

Run: `python -c "from PySide6.QtWidgets import QApplication; from bpi_vif_manager.gui.main_window import MainWindow; app=QApplication([]); w=MainWindow(); w.show(); print('OK', w.windowTitle())"`
Expected: `OK BPi VIF Manager`

```bash
git add src/bpi_vif_manager/gui/main_window.py src/bpi_vif_manager/wireless_manager.py tests/test_main_window.py tests/test_wired_workers.py
git commit -m "feat: wire virtual wired clients tab into main window with guards and self-heal"
```

---

## 手动验证清单（需真机 + 路由器/交换机）

1. WAN 口接路由器 → 创建 2 个客户端 → 路由器 DHCP 列表只看到这 2 个（**无 BPi 自身杂音**），均为独立 MAC、正常上网。
2. 创建时 VLAN 填 100 → 交换机 trunk 环境下该客户端落入 VLAN 100 对应路由器（无交换机时至少验证 `eth1.100` 链路生成、客户端拿 tagged DHCP）。
3. 拔网线 → 全部客户端翻为未关联；插回 → 10s 内恢复。
4. 删除最后一个客户端 → wan/wan6 恢复、标记节消失（`uci show network | grep wcl_meta` 为空）。
5. 创建中强杀 GUI（模拟异常退出）→ 重开 GUI 连接 → 残留客户端被发现显示；全部删除后 wan 自愈还原。
6. 数量压力：一次创建 50 个，观察逐条结果报告（硬件拒绝的条目如实报错）。
