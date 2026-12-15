# 策略路由根治(虚拟客户端独立路由)Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每个虚拟客户端(有线 wcl / 无线 vif)经独立策略路由表走出自己的虚拟网卡,任一客户端的 DHCP 生命周期不再影响其他客户端的下载。

**Architecture:** 纯 UCI:每客户端两个命名节 `*_rule`(ip rule,`src <ip>/32 lookup <table>`)与 `*_rt`(ip route,`interface <逻辑接口名> ... table <table>`),由 netifd 在 network reload 时管理;`*_net` 增加唯一 `metric` 消除主表共享默认路由冲突。rule/route 依赖 DHCP 的 IP/网关,在拿到绑定后由幂等 `ensure_policy_routes()` 写入,并挂在创建完成、连接自愈、仿真启动三处。

**Tech Stack:** Python 3.10+ / pytest / MagicMock;设备侧 netifd UCI(schema 已 spike 验证:`rule.src/lookup/priority`、`route.interface/target 0.0.0.0/0/gateway/table`,`interface` 填逻辑接口名)。

**Spec:** `docs/superpowers/specs/2026-12-15-policy-routing-design.md`

## Global Constraints

- 不在设备写任何脚本/文件;不改 `simulation.py`;不清理 `ip rule 100` 历史残留。
- UCI 命名:有线 `wcl{N}_rule`/`wcl{N}_rt`(随 `wcl{N}_dev/net/zone`);无线 `vif{N}_rule`/`vif{N}_rt`(随 `vif_{N}`/`vif{N}_net`/`vif{N}_zone_*`)。
- 表号/优先级/metric:有线 `1000+N`,无线 `2000+N`(三者同值)。
- rule 字段:`src '<ip>/32'`、`lookup '<table>'`、`priority '<table>'`;route 字段:`interface '<net节名>'`、`target '0.0.0.0/0'`、`gateway '<gw>'`、`table '<table>'`。
- 绑定来源:`network.interface dump` 中 `wcl{N}_net`/`vif{N}_net` 条目 → IP = `ipv4-address[0].address`;网关 = `route[]` 里 `target == "0.0.0.0" and mask == 0` 的 `nexthop`。
- `ensure_*` 仅在有变更时才 `uci_commit("network")` + `rc init network reload`(禁绝每次连接无谓 reload——reload 本身就是扰动)。
- 质量门:`uv run pytest tests/ -v`、`uv run ruff check src/ tests/`、`uv run ruff format --check src/ tests/` 全绿。

## Review Focus

- 反复调用 ensure 必须零副作用(第二次不得重复 uci_add/reload)——本 bug 的本质就是路由被反复扰动。→ Task 1/2 测试钉住。
- 对不存在节执行删除必须幂等(升级前创建的客户端没有 `*_rule`/`*_rt`)。→ Task 2/3 测试钉住。
- 无绑定(无 IP 或无网关)的客户端:只补 metric,不写 rule/route,不报错。→ Task 1/2 测试钉住。
- 换 IP 后 ensure 重建规则(src/网关与现租约不符视为脏)。→ Task 1 测试钉住(update 路径)。
- 有线/无线表号与优先级不得碰撞(1000+N vs 2000+N,且与既有 rule 100 不同)。→ Task 2/3 断言具体值。

---

### Task 1: `policy_routing` 共享助手(暂存 metric/rule/route + commit)

**Files:**
- Create: `src/bpi_vif_manager/policy_routing.py`
- Test: `tests/test_policy_routing.py`

**Interfaces:**
- Consumes: `UbusClient.uci_add(config, type_, name, values)`、`uci_set(config, section, values)`、`uci_delete(config, section, option=None)`、`call(...)`(`ubus_client.py:152-168`)。
- Produces(后续任务依赖,签名固定):
  - `stage_metric(client: UbusClient, net_section: str, metric: int) -> bool`
  - `stage_policy_route(client: UbusClient, *, net_section: str, rule_name: str, route_name: str, table_id: int, ip: str, gateway: str) -> bool`
  - `commit_and_reload(client: UbusClient) -> None`

- [ ] **Step 1: 写失败测试** `tests/test_policy_routing.py`(MagicMock 造 `client.call("uci", "get", {"config": "network"})` 返回 `{"values": {...}}`):

```python
def test_stage_metric_adds_when_missing()      # values 无 metric → uci_set("network","wcl0_net",{"metric":"1000"}) 返回 True
def test_stage_metric_noop_when_same()         # 已是 "1000" → 不调用 uci_set/uci_add,返回 False
def test_stage_policy_route_adds_full_sections()# 无节 → uci_add rule {src:"192.168.88.5/32", lookup:"1000", priority:"1000"} + uci_add route {interface:"wcl0_net", target:"0.0.0.0/0", gateway:"192.168.88.1", table:"1000"},返回 True
def test_stage_policy_route_updates_when_stale()# 节存在但 src/网关不符 → uci_set 新值,返回 True
def test_stage_policy_route_noop_when_same()   # 节值一致 → 零写入,返回 False
def test_stage_policy_route_skips_without_binding()  # ip=="" 或 gateway=="" → 零写入(含 rule/route),返回 False
def test_commit_and_reload()                   # uci_commit("network") + call("rc","init",{"name":"network","action":"reload"}) 各一次
```

- [ ] **Step 2: 运行确认失败** `uv run pytest tests/test_policy_routing.py -v` → FAIL(模块不存在)
- [ ] **Step 3: 实现** `src/bpi_vif_manager/policy_routing.py`。三个函数按上面 Interfaces 的签名与 Global Constraints 的字段值实现;`stage_*` 先用 `client.call("uci", "get", {"config": "network"})` 的 `values` 比对现状(缺→`uci_add`,脏→`uci_set`,净→不写),仅返回是否发生了暂存。
- [ ] **Step 4: 运行确认通过** `uv run pytest tests/test_policy_routing.py -v` → PASS
- [ ] **Step 5: Commit** `git add src/bpi_vif_manager/policy_routing.py tests/test_policy_routing.py && git commit -m "feat: policy routing UCI staging helpers"`

### Task 2: WiredManager:metric、删除连带、绑定解析、`ensure_policy_routes`

**Files:**
- Modify: `src/bpi_vif_manager/wired_manager.py`(`create_client` 78-107、`delete_client` 109-131;新增方法)
- Test: `tests/test_wired_manager.py`

**Interfaces:**
- Consumes(`policy_routing.py`,Task 1 产出):
  - `stage_metric(client: UbusClient, net_section: str, metric: int) -> bool`
  - `stage_policy_route(client: UbusClient, *, net_section: str, rule_name: str, route_name: str, table_id: int, ip: str, gateway: str) -> bool`
  - `commit_and_reload(client: UbusClient) -> None`
- Produces:
  - `WiredManager.get_client_bindings() -> dict[int, dict]` → `{index: {"ip": str, "gateway": str}}`(无绑定的客户端不出现)
  - `WiredManager.ensure_policy_routes() -> bool` → 为所有发现的客户端补 metric(无绑定也补)、为有绑定的补 rule/route;有变更则 commit_and_reload;返回是否变更
  - 常量:表基 `_TABLE_BASE = 1000`;名 `wcl{N}_rule`/`wcl{N}_rt`

- [ ] **Step 1: 写失败测试** `tests/test_wired_manager.py` 追加:

```python
def test_create_client_stages_metric()        # create_client(0,...) 的 uci_add("network","interface","wcl0_net",...) 含 "metric": "1000"
def test_delete_client_removes_policy_sections()# delete_client(0) 调用 uci_delete("network","wcl0_rule") 与 ("network","wcl0_rt")(不存在节不报错——MagicMock 无所谓,断言调用即可)
def test_get_client_bindings_parses_dump()    # dump 中 wcl0_net:ipv4-address[0].address="192.168.88.5"、route 含 {target:"0.0.0.0",mask:0,nexthop:"192.168.88.1"} → {0:{"ip":"192.168.88.5","gateway":"192.168.88.1"}};无默认路由的条目不出现
def test_ensure_policy_routes_stages_and_commits()  # 发现 wcl0 + 绑定 → 调用 stage_metric/stage_policy_route(table_id=1000, rule_name="wcl0_rule", route_name="wcl0_rt"),commit_and_reload 一次,返回 True
def test_ensure_policy_routes_noop_when_clean()     # stage_* 均返回 False → 不 commit_and_reload,返回 False
def test_ensure_policy_routes_backfills_metric_only() # wcl1 无绑定 → 仅 stage_metric("wcl1_net", 1001)
```

- [ ] **Step 2: 运行确认失败** `uv run pytest tests/test_wired_manager.py -v` → 新用例 FAIL
- [ ] **Step 3: 实现** `wired_manager.py`:`create_client` 的 `wcl{N}_net` values 加 `"metric": str(_TABLE_BASE + index)`;`delete_client` 追加两个 `uci_delete`;新增 `get_client_bindings`(解析 `network.interface dump`,按 `wcl(\d+)_net` 取 index)与 `ensure_policy_routes`(对 `discover_existing()` 的每个 index:取绑定 → `stage_metric` +(有绑定时)`stage_policy_route`,任一 True 则 `commit_and_reload`)。
- [ ] **Step 4: 运行确认通过** `uv run pytest tests/test_wired_manager.py -v` → PASS
- [ ] **Step 5: Commit** `git commit -m "feat(wired): per-client policy routing with metric isolation"`

### Task 3: WirelessManager:同构(表基 2000)

**Files:**
- Modify: `src/bpi_vif_manager/wireless_manager.py`(`_configure_vif` 120-169、`delete_vif` 494-…;新增方法)
- Test: `tests/test_wireless_manager.py`

**Interfaces:**
- Consumes(`policy_routing.py`,Task 1 产出,签名同 Task 2 的 Consumes 列表):`stage_metric` / `stage_policy_route` / `commit_and_reload`;`VifConfig.index`(`models.py:41`)。
- Produces: `WirelessManager.get_vif_bindings() -> dict[int, dict]`、`WirelessManager.ensure_policy_routes() -> bool`;表基 `_TABLE_BASE = 2000`;名 `vif{N}_rule`/`vif{N}_rt`。

- [ ] **Step 1: 写失败测试** `tests/test_wireless_manager.py` 追加:

```python
def test_create_vif_stages_metric()           # create_vif(VifConfig(index=3,...)) 的 uci_add("network","interface","vif3_net",...) 含 "metric": "2003"
def test_delete_vif_removes_policy_sections() # delete_vif(3) 调用 uci_delete("network","vif3_rule")/("network","vif3_rt")
def test_get_vif_bindings_parses_dump()       # 与 Task 2 同构,key 为 vif{N}_net
def test_ensure_policy_routes_stages_and_commits() # table_id=2003、rule_name="vif3_rule"、route_name="vif3_rt"
def test_ensure_policy_routes_noop_when_clean()
```

- [ ] **Step 2: 运行确认失败** `uv run pytest tests/test_wireless_manager.py -v` → 新用例 FAIL
- [ ] **Step 3: 实现** `wireless_manager.py`:
  - `_configure_vif` 中 `uci_add("network", "interface", config.network_name, ...)` 的 values 增加 `"metric": str(_TABLE_BASE + config.index)`(`_TABLE_BASE = 2000`,模块级常量);
  - `delete_vif` 追加 `self._client.uci_delete("network", f"vif{index}_rule")` 与 `("network", f"vif{index}_rt")`;
  - 新增 `get_vif_bindings() -> dict[int, dict]`:解析 `self._client.call("network.interface", "dump", {})` 的 `interface` 列表,取名匹配 `^vif(\d+)_net$` 的条目,index 来自捕获组;IP = `ipv4-address[0].address`(空列表跳过);gateway = `route` 列表中 `target == "0.0.0.0" and mask == 0` 的 `nexthop`(找不到跳过);返回 `{index: {"ip": ..., "gateway": ...}}`;
  - 新增 `ensure_policy_routes() -> bool`:遍历 `discover_existing()` 的 index,先 `policy_routing.stage_metric(self._client, f"vif{index}_net", _TABLE_BASE + index)`,有绑定再 `policy_routing.stage_policy_route(self._client, net_section=f"vif{index}_net", rule_name=f"vif{index}_rule", route_name=f"vif{index}_rt", table_id=_TABLE_BASE + index, ip=绑定["ip"], gateway=绑定["gateway"])`;任一返回 True 则 `policy_routing.commit_and_reload(self._client)` 一次并返回 True,否则返回 False。
- [ ] **Step 4: 运行确认通过** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat(wireless): per-vif policy routing with metric isolation"`

### Task 4: 三处挂钩 + i18n + README

**Files:**
- Modify: `src/bpi_vif_manager/webapp/ops.py`(`run_create_vifs` 循环后 58-88、`run_create_wired` 循环后 261-314、`run_reconnect_vifs` 末尾 193-259)、`src/bpi_vif_manager/webapp/session.py:385-412`(连接自愈:无线在 `if existing:` 分支调 `manager.ensure_policy_routes()`,有线在 `else:` 分支调 `self.wired_manager.ensure_policy_routes()`)、`src/bpi_vif_manager/webapp/app.py:326-355`(`simulation_start` 在 `sim_targets` 前)、`src/bpi_vif_manager/webapp/i18n.py`、`README.md`
- Test: `tests/test_web_sim_routes.py`、`tests/test_web_session.py`

**Interfaces:**
- Consumes: Task 2/3 的 `ensure_policy_routes() -> bool`(两者同名同签名)。
- Produces: i18n 键 `policy_route_failed`(zh:「策略路由补齐失败:{error}」/ en:「Failed to provision policy routes: {error}」)。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_web_sim_routes.py
def test_simulation_start_ensures_policy_routes()  # start 前 wired_manager.ensure_policy_routes 被调用一次(其异常不影响 start)
# tests/test_web_session.py
def test_connect_ensures_policy_routes_for_existing() # 既有 wcl/vif 存在时连接流程调用两 manager 的 ensure_policy_routes
```

- [ ] **Step 2: 运行确认失败** → 新用例 FAIL
- [ ] **Step 3: 实现**:挂钩统一形态 `try: manager.ensure_policy_routes() except Exception as e: log("WARN", "policy_route_failed", error=e)`——ops 三处放在各自流程末尾;session 连接自愈两处放在发现既有客户端的分支里;app.py 在 `targets = session.sim_targets(...)` 之前(`session.wired_manager` 非 None 时)。i18n 两个语言表加 `policy_route_failed`;README「Tab 3」小节补一句:虚拟有线/无线客户端均按客户端独立策略路由(DHCP 续租互不影响)。
- [ ] **Step 4: 运行确认通过** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat(web): provision policy routes on create/reconnect/connect/sim-start"`

### Task 5: 全量验证

**Files:** 无新文件;必要时修红。

- [ ] **Step 1: 全测试** `uv run pytest tests/ -v` → 全 PASS(含既有 test_wired_manager/test_wireless_manager/test_web_* 不回归)
- [ ] **Step 2: 静态检查** `uv run ruff check src/ tests/`、`uv run ruff format --check src/ tests/`、`uv run pyright src/` → 全绿
- [ ] **Step 3: 设备端清单(人工,可选)**:创建 2 个虚拟有线客户端 → 设备上 `ip rule` 见 `from <ip> lookup 100x`、`ip route show table 100x` 见 `default via <gw> dev wclx`;仿真下载中续租其他客户端不影响;删除客户端后两节消失。
- [ ] **Step 4: Commit(如有修复)** `git commit -m "test/fix: green suite for policy routing"`
