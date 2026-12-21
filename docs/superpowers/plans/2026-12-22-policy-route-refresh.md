# Policy Route Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复无线客户端 DHCP 租约变化后的策略路由失败重试，以及断连/重连后的旧轮询竞态，并重启软件供用户验收。

**Architecture:** DeviceSession 将最后一次成功修复的绑定快照绑定到当前 manager/连接代次；刷新期间设备调用在锁外执行，缓存提交与状态发布在现有会话锁内核验。轮询使用既有间隔，WirelessManager 可使用本轮传入的绑定快照，避免路由修复内部另读租约。

**Tech Stack:** Python >=3.10、pytest、FastAPI、ubus/UCI；Windows 原路径启动脚本。无新增依赖。

**Spec:** docs/superpowers/specs/2026-12-22-policy-route-refresh-design.md

## Global Constraints

- 用户已选定功能方案 A 和当前目录功能分支管理；main 保持不变，验收后再另行决定合并。
- 已有 Codex 修改先以三个明确文件单独提交：src/bpi_vif_manager/webapp/session.py、tests/test_web_session.py、tests/web_fakes.py。
- 不提交 firmware/、data/、logs/、runtime/ 或浏览器/测试临时文件，不使用全目录 git add。
- 任何产品代码之前先观察对应测试因未实现预期行为而失败；验证该修复时不得修改断言以迁就代码。
- 不真实连接或修改路由器进行自动测试；受控 UbusClient 仅存在于测试。
- 设备调用不得放在 DeviceSession._lock 内；不声称能取消已经到达设备的写入，仅阻止旧 tick 提交本地状态或启动新的设备工作。
- 不在本次引入 IPv6、规则清理策略、手工 UCI 漂移检测、设备端脚本、额外重试定时器或路由架构重构。

## Review Focus

- uci_set 暂时失败后，相同绑定下轮必须重试，成功后才停止写入：Task 1 的真实 ubus 层回归。
- 新 IP 或网关与本轮传入绑定一致，不能被内部另读的新租约覆盖，也不能跳过仅有网关变化：Task 1 的绑定快照与网关回归。
- 租约未绑定时连接阶段仍补齐 metric，轮询不能把空绑定记为成功并阻止后续重试：Task 1 的兼容回归。
- 阻塞读取/修复超过两秒 join 超时后，旧 tick 不能恢复快照或发布旧客户端行：Task 2 的受控线程测试。
- 断开再接入新 manager 后，旧 tick 不得写入新快照、调用新 manager 或记录过期警告：Task 2 的重连测试。

## 初始 Git / 基线

- [ ] 确认 fix/policy-route-refresh 不存在，创建该分支，保持当前三个修改文件。
- [ ] 用已安装 pytest 的开发 Python 执行 python -m pytest -p no:cacheprovider -q，保存基线证据（之前已有 634 passed / 1 deprecation warning，仍需本次新鲜运行）；启动仍用原 runtime。
- [ ] 暂存且只提交上述三个 Codex 修改文件；确认未跟踪固件保持不动。

---

### Task 1: 成功绑定快照与失败重试

**Files:**
- Modify: src/bpi_vif_manager/webapp/session.py
- Modify: src/bpi_vif_manager/wireless_manager.py
- Modify: tests/web_fakes.py
- Test: tests/test_web_session.py

**Interfaces:**
- Consumes: DeviceSession._lock、_disconnect_generation、WirelessManager.get_vif_bindings()、policy_routing.stage_policy_route()/stage_metric()/commit_and_reload()。
- Produces: WirelessManager.ensure_policy_routes(*, bindings: dict[int, dict] | None = None, force_commit: bool = False) -> bool；None 保持原来的自行读取行为；默认无变化返回 False，force_commit=True 的连接/绑定重试检查点执行 commit/reload 并返回 True，用于修复 uci/get 已显示但未提交的配置。
- Produces: DeviceSession._refresh_policy_routes(manager: WirelessManager, generation: int, *, force: bool = False) -> None；持有独立策略刷新锁，设备工作完成后只在 manager/代次仍有效时更新快照。force=True 用于连接阶段允许空绑定时幂等补齐 metric；轮询仅绑定变化或快照未成功时调用。

- [ ] **Step 1: 写真实 ubus 层失败/重试回归**

在 test_web_session.py 添加受控 LeaseUbus(FakeUbusClient)，只替换外部传输/设备行为；沿用真实 WirelessManager 和 policy_routing。fixture 返回 session/client/manager，无线 vif_0 与 vif0_net 字段应完整支持现有读取路径，初始 IP 为 192.168.88.10、网关为 192.168.88.1。

```python
def test_poll_retries_policy_route_after_transient_ubus_failure(monkeypatch):
    session, client, manager = make_lease_policy_session(monkeypatch)
    client.set_lease("192.168.88.12", "192.168.88.1")
    client.fail_next_policy_write()
    session.poll_vif_statuses([0])  # 一次 uci_set 失败，状态上报仍继续
    session.poll_vif_statuses([0])  # 相同绑定必须重试并成功
    assert client.network["vif0_rule"]["src"] == "192.168.88.12/32"
    assert client.network["vif0_rt"]["gateway"] == "192.168.88.1"
    assert client.commits == 1
    assert client.reloads == 1
    session.poll_vif_statuses([0])
    assert client.reloads == 1
```

- [ ] **Step 2: 观察 RED**

运行 python -m pytest -p no:cacheprovider tests/test_web_session.py::test_poll_retries_policy_route_after_transient_ubus_failure -v。应因第二轮没有重试而失败，而不是导入/拼写错误。

- [ ] **Step 3: 用最小实现验证 GREEN**

扩展 ensure_policy_routes 的 bindings 参数，提供时不再自行读取；FakeWirelessManager 同签名扩展。将轮询刷新集中到 _refresh_policy_routes，先修复再保存快照；失败不更新快照，仍报告状态。force=True 保留连接时的空绑定补齐行为。写快照前检查当前 manager/连接代次，真实设备调用不在会话锁内。避免重复策略刷新或新租约读取覆盖本轮绑定。

- [ ] **Step 4: 补齐边界回归并验证**

新增：
- test_policy_repair_uses_the_requested_binding_snapshot：设备当前租约已变化，但 ensure(bindings=...) 必须使用调用方指定快照；rule.src 和 rt.gateway 分别核对。
- test_poll_repairs_gateway_only_lease_change：IP 不变、网关由 .1 变 .2，真实 UCI 网关必须更新且只 reload 一次。
- test_connect_backfills_policy_metrics_before_dhcp_binding：空绑定也补齐 metric，随后有租约的轮询再补齐 rule/route。

运行新增定向测试和完整 pytest；确认通过。基线已有的 Starlette TestClient 弃用警告单独报告，不混同失败。

- [ ] **Step 5: 提交此任务**

只暂存本任务修改文件，git commit -m "fix(web): retry policy routes after failed lease repair"。按用户选定的 native 方式，本任务记录测试结果，整体独立审查在 Task 2 后执行。

---

### Task 2: 当前连接所有权与过期轮询隔离

**Files:**
- Modify: src/bpi_vif_manager/webapp/session.py
- Test: tests/test_web_session.py

**Interfaces:**
- Consumes: Task 1 的 _refresh_policy_routes(manager, generation, *, force=False)、现有 _disconnect_generation、DeviceSession._lock。
- Produces: poll_vif_statuses(indices: list[int]) -> None；入口捕获当前 manager/代次，整个 tick 使用捕获值，且设备工作与状态提交/发布之间不存在断连状态复活窗口。不新增公开业务 API。

- [ ] **Step 1: 写受控断连回归**

使用 threading.Event 在第一次 get_vif_bindings 进入后暂停；由真实 _VifPoller 启动线程并登记为 session._poller，等待 entered 后调用真实 disconnect()，验证其 join 超时路径。finally 中先释放事件，再 join/停止，确保测试失败也不遗留线程。

```python
def test_blocked_binding_dump_cannot_restore_snapshot_after_disconnect(monkeypatch):
    session, release, entered, poller = start_blocked_lease_poll(monkeypatch)
    disconnect_lease_session(session)
    events_before_release = session.events.history()
    release.set()
    finish_lease_poller(poller)
    assert session.manager is None
    assert session._policy_binding_snapshot is None
    assert session._vif_statuses == []
    assert_latest_vif_event_is_empty(session)
    assert no_new_policy_warning(session, events_before_release)
```

辅助函数在测试文件中创建确定的阻塞/恢复条件和真实线程，不以时间 sleep 判断就绪。验证断连确实完成且旧读取尚未返回，再释放旧 tick。

- [ ] **Step 2: 观察 RED**

运行该定向测试，预期旧 tick 重新写入快照或发布旧状态而失败，不是线程清理/fixture 错误。

- [ ] **Step 3: 最小修复并验证 GREEN**

整个 poll_vif_statuses 捕获 manager/代次，所有动态 self.manager 使用点改为捕获值。在读取与提交阶段检查所有权；快照、过滤后的状态及发布处于当前代次保护之下，断开时同锁清理。旧连接错误不发新警告，旧状态不复活。连接阶段策略快照更新同样受 manager/代次保护；不取消既有两秒 join 的契约。

- [ ] **Step 4: 补齐重连与修复返回后的竞态**

新增：
- test_old_policy_poll_cannot_overwrite_reconnected_snapshot：旧读取阻塞时断开并接入新 manager，释放旧 tick 后新 manager/快照不被覆盖，新 manager 不被旧 tick 调用。
- test_failed_policy_repair_after_disconnect_does_not_log：在 ensure 返回前阻塞，断连后恢复 UbusError，不记录旧连接的过期警告、不更新快照。

运行定向测试和完整 pytest。旧状态、快照和日志的断言均基于行为，而非 private 方法存在。

- [ ] **Step 5: 提交此任务并进行整体独立审查**

只暂存本任务文件，git commit -m "fix(web): isolate policy polling from stale sessions"。按 native 方式，此时独立审查从原始基线到 HEAD 的完整差异，检查确认前发现的问题、测试真实性、锁顺序与线程清理；任何重要问题先修复并复验。

---

## 最终验证与重启

- [ ] 新鲜执行 python -m pytest -p no:cacheprovider -q，记录数量和退出码；1 个既有 Starlette 弃用警告仍需说明。
- [ ] 若项目已有 ruff/pyright，执行 .build-venv/Scripts/ruff.exe check 与 .build-venv/Scripts/pyright.exe；不自动安装工具，若配置本身的既有失败单独报告并核实新增代码。
- [ ] git diff --check；git status --short；git diff main...HEAD --stat；确认 main 不变且固件资产未提交。
- [ ] 核对旧进程 13600 的实际命令行、退出/启动端点与服务清单，只重启该软件，不触碰其他应用或 DSH。
- [ ] 通过软件自己的退出流程重启原目录 launcher，保留 data/ 和 logs/；后台进程持续运行，不阻塞在无限启动命令。
- [ ] 核验新 PID、实际 URL、HTTP 状态及 /api/ping 应用身份；有现有设备则只读取状态确认服务可用，不把真实联网验收冒充已通过。
- [ ] 告知用户当前功能分支、提交号、测试结果和可访问地址；用户实际验证 DHCP、网关/DNS 与目标访问，再决定合并 main。

## 最终审查补充（同一次 native ONE fix pass）

独立审查后，成功旧修复中的断连/同配置重连场景实际通过，审查者撤回“索引顺序导致新连接失去轮询”的结论，未实施该冗余改动。其余反馈按 TDD 修正并保留回归：

- 未提交 UCI：有效配置视图已是新值但 commit 失败，旧 applied 配置未更新；新增 PendingUbus 的 staged/committed 分离与失败 commit→同绑定重连测试，要求真正应用并 reload。
- 断连清理：旧 teardown 不得在新 manager 接入后清空/停止新对象或晚发 disconnected；新增受控旧模拟 stop 与状态发布回归。
- live manager：旧 generation=None attach 不得覆盖已替换的 wired_manager/状态；新增旧有线发现阻塞时新 manager 接入的回归。
- 保留成功旧修复期间断连重连测试作为覆盖；不改写原 attach 索引顺序。

5 个新增测试与上述测试文件、完整套件一起作为最终反馈提交。详见 ledger 的 RED→GREEN、撤回决定及验证命令；设备网络实际连通性仍由用户验收。
