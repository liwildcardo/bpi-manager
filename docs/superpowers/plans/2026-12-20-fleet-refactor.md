# 多路由器集群重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把单设备 BPI Manager 改造成"功能优先 + 通道条作用域"的多路由器集群控制台：设备持久纳管、按设备隔离的既有功能、全群仿真（记起跑时间）、四层实时监控与统一导出。

**Architecture:** 后端新增 `DevicesStore`（DPAPI 密文凭据）与 `FleetManager`（`{device_id → DeviceSession}` 注册表、作用域、有界 fan-out），旧单设备路由整体迁到 `/api/devices/{device_id}/…` 前缀，新增 fleet 级路由、SQLite 监控采样与 CSV 导出。前端换成 K1 通道控制台外壳（全局作用域 + 通道条 + 满宽功能页），每页读取"作用域内设备"的聚合数据，图表用自绘 SVG。

**Tech Stack:** FastAPI + pydantic v2 + stdlib sqlite3 + Windows DPAPI（ctypes）；React 18 + TypeScript + Ant Design 5 + Vite；pytest + TestClient。不新增任何依赖。

**Spec:** `docs/superpowers/specs/2026-12-20-fleet-refactor-design.md`

## Global Constraints

- 单设备语义（超时、重试、锁、清理）不改；多设备 = 每台一份 `DeviceSession`。
- 设备级 API 一律 `/api/devices/{device_id}/…`；信封 `{"ok":bool,"data":…}`；慢操作 `{"job_id"}`。
- 所有 per-device SSE 事件必须带 `device_id`（`log`/`state`/`vifs`/`wired`/`sim-progress`/`capture-stats`/`scan`/`monitor`/`job`）；fleet 级事件（`scope`/`fleet`）除外。
- 密码只以 DPAPI 密文存盘；永不进日志、事件、URL、state 响应。
- fan-out 并发上限 4；仿真启动每台记录 `started_at`；单台失败不使整批失败。
- 作用域是前端全局唯一状态，变化即 `POST /api/fleet/scope` 同步；后端只推送作用域内设备的监控采样。
- 无上限设备：表格 >200 行启用虚拟滚动；通道条横向滚动 + 主控固定；不得一次性渲染/查询全部采样点。
- 设计点 ≤10 台 × ≤20 客户端；采样默认 5s；原始保留 7 天，1 分钟降采样保留 30 天。
- 中英双语（zh/en）；深/浅主题；不新增第三方依赖。
- Windows 10/11 目标（DPAPI 仅 Windows；非 Windows 测试跳过）。

## Review Focus

1. 同一 host 重复添加（大小写/空白差异）→ 拒绝并给可读错误，不产生两台"同一台"。
2. fan-out 中某台 SSH 超时/抛错 → 其他设备照常完成，`per_device[id].state == "error"`，job 本身仍 `done`。
3. 监控探测目标不可达（ICMP 被过滤）→ `ping_wan_loss == 1.0`、采样线程不崩、不把在线客户端误标 offline。
4. scope 引用已移除/未知设备 id → 后端忽略并回推清理后的 scope，前端不显示幽灵通道。
5. 导出进行中设备被移除或改名 → 导出仍成功；行内 `device_id` 稳定，`device_name` 取导出时快照。

---

### Task 1: 设备清单存储与 DPAPI 加密

**Files:**
- Create: `src/bpi_vif_manager/webapp/secrets.py`
- Create: `src/bpi_vif_manager/webapp/devices.py`
- Test: `tests/test_device_store.py`

**Interfaces:**
- Produces: `secrets.SecretsError(Exception)`; `secrets.protect(plain: str) -> str`（返回 `"dpapi1:"+base64`）; `secrets.unprotect(token: str) -> str`.
- Produces: `devices.DeviceStoreError(UserError)`; `@dataclass DeviceRecord(id: str, host: str, username: str, name: str, password_cipher: str, created_at: float)`.
- Produces: `DeviceStore(path: Path | None = None, *, encrypt=secrets.protect, decrypt=secrets.unprotect)`；默认路径 `Path.home()/".bpi-fleet"/"devices.json"`；方法 `list() -> list[DeviceRecord]`、`get(id) -> DeviceRecord | None`、`add(host, username, password, name="") -> DeviceRecord`、`update(id, *, host=None, username=None, password=None, name=None) -> DeviceRecord`、`remove(id) -> None`、`password_of(rec) -> str`。
- Rules: host 去首尾空白；重复 host（忽略大小写）→ `DeviceStoreError`；未知 id → `DeviceStoreError`；原子写（临时文件 + `os.replace`），文件 JSON `{"devices":[…]}`,；`id = uuid.uuid4().hex[:12]`；文件损坏 → `DeviceStoreError`。

- [ ] **Step 1: 写失败测试** `tests/test_device_store.py`

```python
import sys
import pytest
from bpi_vif_manager.webapp.devices import DeviceStore, DeviceStoreError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")


def make_store(tmp_path) -> DeviceStore:
    return DeviceStore(path=tmp_path / "devices.json")


def test_add_persists_across_reload(tmp_path):
    rec = make_store(tmp_path).add("192.168.199.1", "root", "s3cret", name="lab-1")
    again = make_store(tmp_path).get(rec.id)
    assert again is not None and again.host == "192.168.199.1" and again.name == "lab-1"
    assert make_store(tmp_path).password_of(again) == "s3cret"


def test_password_is_not_plaintext_on_disk(tmp_path):
    make_store(tmp_path).add("192.168.199.1", "root", "s3cret")
    assert "s3cret" not in (tmp_path / "devices.json").read_text(encoding="utf-8")


def test_duplicate_host_rejected(tmp_path):
    store = make_store(tmp_path)
    store.add("192.168.1.1", "root", "pw")
    with pytest.raises(DeviceStoreError):
        store.add(" 192.168.1.1 ", "root", "pw2")


def test_update_can_rotate_password(tmp_path):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.1", "root", "old")
    store.update(rec.id, password="new", name="renamed")
    assert store.password_of(store.get(rec.id)) == "new"
    assert store.get(rec.id).name == "renamed"


def test_remove_and_unknown_id(tmp_path):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.2", "root", "pw")
    store.remove(rec.id)
    assert store.get(rec.id) is None
    with pytest.raises(DeviceStoreError):
        store.remove(rec.id)
```

- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_device_store.py -q` → `ModuleNotFoundError: ... devices`

- [ ] **Step 3: 实现 `secrets.py`** — Windows DPAPI：`ctypes.windll.crypt32.CryptProtectData` / `CryptUnprotectData`，`DATA_BLOB` 结构体 `(DWORD cbData, POINTER(BYTE) pbData)`，flag `0x01` (`CRYPTPROTECT_UI_FORBIDDEN`)，输出用 `ctypes.windll.kernel32.LocalFree` 释放；`protect` 返回 `"dpapi1:" + base64.b64encode(blob)`；`unprotect` 前缀不对或系统调用失败 → `SecretsError`。

- [ ] **Step 4: 实现 `devices.py`**（`DeviceStore` 如上；`add`/`update` 把明文密码经 `encrypt` 变 `password_cipher` 再落盘；`list()` 按 `created_at` 升序）。

- [ ] **Step 5: 跑测试** — `uv run pytest tests/test_device_store.py -q` → PASS（全部通过）。

- [ ] **Step 6: 提交** — `git add src/bpi_vif_manager/webapp/secrets.py src/bpi_vif_manager/webapp/devices.py tests/test_device_store.py && git commit -m "feat(webapp): persist device inventory with DPAPI-protected credentials"`

---

### Task 2: FleetManager（注册表、作用域、有界 fan-out、移除清理）

**Files:**
- Create: `src/bpi_vif_manager/webapp/fleet.py`
- Modify: `src/bpi_vif_manager/webapp/session.py`（`__init__` 加 `device_id` 参数；`log()` 加 `device_id`；`state_snapshot()` 加 `device_id`；新增 `cleanup_for_removal()`）
- Modify: `src/bpi_vif_manager/webapp/jobs.py`（`Job.device_id`、`submit(..., device_id="")`、snapshot/emit 带 `device_id`）
- Test: `tests/test_fleet.py`

**Interfaces:**
```python
class FleetError(UserError): ...
class DeviceNotFound(FleetError): ...

class FleetManager:
    def __init__(self, events, jobs, store, *,
                 probe: Callable[[str], bool] | None = None,
                 session_factory: Callable[[str, EventBus, JobManager], DeviceSession] | None = None) -> None
    language: str
    def records(self) -> list[DeviceRecord]
    def get(self, device_id: str) -> DeviceRecord            # raises DeviceNotFound
    def session(self, device_id: str) -> DeviceSession        # lazy create; DeviceNotFound
    def online(self, device_id: str) -> bool                  # 缓存 10s；probe(host)
    def refresh_online(self) -> None                          # 并发 4
    def state_snapshot(self) -> dict
    def set_scope(self, ids: list[str]) -> list[str]
    def scope(self) -> list[str]
    def set_language(self, lang: str) -> None
    def add_device(self, host, username, password, name="") -> DeviceRecord
    def update_device(self, device_id: str, **changes) -> DeviceRecord
    def test_connection(self, host, username, password) -> Job
    def connect_device(self, device_id: str) -> Job
    def remove_device(self, device_id: str) -> Job
    def fanout(self, kind: str, fn: Callable[[DeviceSession], Any],
               device_ids: list[str] | None = None) -> Job
    def lifeline_tick(self, now: float | None = None) -> None
    def start_lifeline(self) -> None              # daemon 线程每 10s 调 lifeline_tick
    def shutdown_all(self) -> None
```
- Rules: `state_snapshot()` = `{"devices": [{**session.state_snapshot(), "id": rec.id, "name": rec.name, "host": rec.host, "online": …}, …], "scope": self.scope(), "language": self.language}`；`set_scope` 过滤未知 id、存内存、publish `{"type":"scope","ids":[…]}` 并返回清理后的列表；默认 scope = 全部设备 id；`add_device` 后补 scope 并 publish `{"type":"fleet"}`。
- `fanout`：`jobs.submit(kind, _run)`；`ThreadPoolExecutor(max_workers=4)`；结果 `{"done": int, "total": int, "per_device": {id: {"state": "done"|"error", "result": Any, "error": str|None, "started_at": float}}}`；单台异常只落 `state="error"`，job 仍 `done`。
- `remove_device` job：`session(id).cleanup_for_removal()` 成功 → `store.remove(id)`、丢会话、scope 剔除并 publish、publish `{"type":"fleet"}`；失败则保留记录并让 job 报错。
- `DeviceSession.cleanup_for_removal() -> None`：停 pollers/sims/captures；`manager is None` → 抛 `SessionError(tr("not_connected"))`；`manager.cleanup_all_vifs()`、`wired_manager.cleanup_all()`；异常作为 `SessionError` 抛出。
- `connect_device(id)`：`rec = get(id)`；`session(id).connect(rec.host, rec.username, store.password_of(rec))`（旧 `DeviceSession.connect` 签名不变）。
- `test_connection`：job 用 `UbusClient` login + `WirelessManager.get_radios`（同旧 `_job_connect`），返回 `{"radios": n}`，失败消息同旧逻辑。
- `DeviceSession` 里所有 `jobs.submit(...)` 传 `device_id=self.device_id`。
- **会话生命周期**（spec §5.4）：`lifeline_tick()` = 刷新 `refresh_online()`；对"曾连接过（session.manager 非 None 过）但现在 manager is None 且在线"的设备按指数退避（5s → 10s → 20s → 40s → 60s 封顶）自动调用 `connect_device`；连续 5 次失败后停止自动重试，只保留手动"重试连接"。手动 connect 成功重置该设备的计数。`start_lifeline()` 起 daemon 线程循环（`stop_lifeline()` 用于 shutdown）。测试直接调 `lifeline_tick(now)` 不依赖真实时间。

- [ ] **Step 1: 写失败测试** `tests/test_fleet.py`（`FakeSession` 接受 `(events, jobs, device_id=…)`）

```python
def test_session_log_events_carry_device_id():
    events = EventBus(); jobs = JobManager(events)
    s = DeviceSession(events, jobs, device_id="dev01")
    s.log("INFO", "disconnected_log")
    log = [e for e in events.history() if e["type"] == "log"][-1]
    assert log["device_id"] == "dev01"
    assert s.state_snapshot()["device_id"] == "dev01"


def test_fanout_partial_failure_is_per_device(monkeypatch, tmp_path):
    # fleet with 2 records; monkeypatch fleet_mod.DeviceSession -> FakeSession
    seen = []
    def fn(s):
        if s.device_id == a: return 42
        raise RuntimeError("boom")
    job = fleet.fanout("probe_fan", fn)
    wait_done(job)
    assert job.state == "done"
    pd = job.result["per_device"]
    assert job.result["total"] == 2 and job.result["done"] == 2
    assert pd[a]["state"] == "done" and pd[a]["result"] == 42 and isinstance(pd[a]["started_at"], float)
    assert pd[b]["state"] == "error" and "boom" in pd[b]["error"]


def test_set_scope_filters_unknown_ids():
    got = fleet.set_scope([a, "ghost"])
    assert got == [a] and fleet.scope() == [a]


def test_remove_device_cleans_then_removes():
    job = fleet.remove_device(a); wait_done(job)
    assert fake_session.cleaned is True
    assert store.get(a) is None and a not in fleet.scope()


def test_remove_device_keeps_record_when_cleanup_fails():
    fake_session.cleanup_fails = True
    job = fleet.remove_device(a); wait_done(job)
    assert job.state == "error" and store.get(a) is not None


def test_shutdown_all_calls_shutdown_on_every_session():
    fleet.shutdown_all()
    assert all(s.shutdown_called for s in fakes)


def test_lifeline_reconnects_after_drop_and_gives_up_after_five(monkeypatch):
    # fake session: connect() sets manager; drop by setting manager=None
    fleet.lifeline_tick(now=100.0)        # 首次：标记曾在线 / 尝试重连
    assert fake_session.connect_calls == 1
    for t in (105, 115, 125, 135, 145):
        fleet.lifeline_tick(now=float(t))  # 每次 connect 都失败（仍 manager=None）
    fleet.lifeline_tick(now=300.0)
    assert fake_session.connect_calls == 6   # 首次 + 5 次重试后放弃，不再增长
```
（`wait_done(job)`：轮询到 `job.state in ("done","error")`，超时 5s 断言失败。已有 `tests/web_fakes.py` 风格可参考。）

- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_fleet.py -q` → `ModuleNotFoundError: ... fleet`

- [ ] **Step 3: 实现**——`jobs.py` 改动、`session.py` 改动（`__init__(..., device_id: str = "")`，`log()` 的 publish 字典加 `"device_id": self.device_id`，`state_snapshot()` 加同字段，新增 `cleanup_for_removal`）、`fleet.py` 按上面接口。`probe` 默认：`socket.create_connection((host, 22), timeout=1.0)` 成功→True。

- [ ] **Step 4: 跑测试** — `uv run pytest tests/test_fleet.py tests/test_web_session.py tests/test_web_simulation.py -q` → PASS

- [ ] **Step 5: 提交** — `git add src/bpi_vif_manager/webapp/fleet.py src/bpi_vif_manager/webapp/session.py src/bpi_vif_manager/webapp/jobs.py tests/test_fleet.py && git commit -m "feat(webapp): add FleetManager with per-device sessions, scope and bounded fan-out"`

---

### Task 3: 设备维度路由改造（后端 API 全面迁移）

**Files:**
- Create: `src/bpi_vif_manager/webapp/device_api.py`
- Modify: `src/bpi_vif_manager/webapp/app.py`
- Modify: `src/bpi_vif_manager/webapp/launcher.py`
- Modify tests: `tests/test_web_api.py`, `tests/test_web_sim_routes.py`
- Test: `tests/test_fleet_api.py`

**Interfaces:**
- `app.create_app(fleet: FleetManager) -> FastAPI`（替换原 `create_app(session)`）。
- `device_api.build_device_router(fleet) -> APIRouter`，前缀 `/api/devices/{device_id}`；每个 handler 第一行 `s = fleet.session(device_id)`；DeviceNotFound 用 `guarded` 映射成 `{"ok":false,"error":{...}}`。
- 搬入 router 的旧路由（路径去掉 `/api` 前缀后接在 device 前缀下）：`connect`（无 body，改用 `fleet.connect_device(device_id)`）、`disconnect`、`state`、`system/info`、`system/fan`、`system/lan-ip`、`system/packages`（上传）、`scan`、`vifs`、`vifs/delete`、`vifs/reconnect`、`vifs/refresh`、`vifs/status`、`wired`、`wired/delete`、`wired/refresh`、`wired/status`、`poll/interval`、`capture/start|stop|status`、`simulation/start|stop|status|row/delete`。请求体模型和返回形状不变。
- 新增 fleet 级路由（留在 `app.py`）：
  - `GET /api/fleet/state` → `fleet.state_snapshot()`
  - `POST /api/fleet/scope` body `{"ids": [...]}` → 清理后的 ids 数组
  - `GET /api/devices` → `[{id, host, username, name, online}]`
  - `POST /api/devices` body `{host, username="root", password="", name=""}` → `{id, host, username, name, online}`（**不含密码**）
  - `PATCH /api/devices/{device_id}` body 任意子集 `{host?, username?, password?, name?}` → 同上
  - `POST /api/devices/test` body `{host, username="root", password=""}` → `{"job_id"}`
  - `DELETE /api/devices/{device_id}` → `{"job_id"}`
  - `POST /api/language` → `fleet.set_language(lang)`；其余全局路由不变：`GET /api/jobs/{id}`、`GET /api/events`、`/api/fs/dirs`、`/api/ping|hello|goodbye`、`/api/shutdown`（改为 `fleet.shutdown_all()`）。
- `launcher.py`：`store = DeviceStore(); fleet = FleetManager(events, jobs, store); app = create_app(fleet)`。

- [ ] **Step 1: 写失败测试** `tests/test_fleet_api.py`（fixture 仿 `tests/test_web_api.py::make_client`：`EventBus`/`JobManager`/`DeviceStore(tmp_path)`/`FleetManager`；用 `monkeypatch` 把 `session_mod.WirelessManager/WiredManager/UbusClient` 换成 `tests.web_fakes` 的 Fake；`client.post("/api/devices", json={...})` 拿 id）
  - `test_fleet_state_shape` — `GET /api/fleet/state` 的 `data["devices"][0]` 有 `id/name/online` 且 `data["scope"] == [id]`、`data["language"] in ("en","zh")`
  - `test_add_device_response_never_contains_password` — 响应 JSON 全文不含明文密码
  - `test_scope_roundtrip` — `POST /api/fleet/scope {"ids":[id]}` → `data == [id]`
  - `test_unknown_device_404_envelope` — `GET /api/devices/nope/state` → `ok is False` 且 `error["code"] == "not_found"`
  - `test_connect_uses_stored_credentials` — `POST /api/devices/{id}/connect`（无 body）→ job done → `GET /api/fleet/state` 里该设备 `connected is True`
  - `test_device_scoped_system_route` — `GET /api/devices/{id}/system/info` 返回信封且 `ok is True`（连接后）
- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_fleet_api.py -q` → 404 / ImportError
- [ ] **Step 3: 实现** — 建 `device_api.py` 把 app.py 中设备级 handler 原样搬走，`app.py` 保留 fleet 级 + 全局路由并 `app.include_router(build_device_router(fleet))`；`launcher` 接 `FleetManager`。
- [ ] **Step 4: 迁移旧测试** — `tests/test_web_api.py` / `tests/test_web_sim_routes.py`：`make_client` 改为造 fleet + `POST /api/devices` 固定一台设备；定义 `BASE = f"/api/devices/{device_id}"`，把设备级 URL（`/api/connect`→`{BASE}/connect`、`/api/system/...`、`/api/vifs...`、…）机械替换；全局 URL（`/api/jobs/`、`/api/events`、`/api/language`、`/api/fs/dirs`、`/api/ping` 等）保持不变；`client.session_under_test` 指向 `fleet.session(device_id)`；`/api/connect` 的 JSON body 改成先 `POST /api/devices` 再 `POST {BASE}/connect`（无 body）。
- [ ] **Step 5: 跑测试** — `uv run pytest tests/test_fleet_api.py tests/test_web_api.py tests/test_web_sim_routes.py -q` → PASS
- [ ] **Step 6: 提交** — `git add -A src/bpi_vif_manager/webapp/app.py src/bpi_vif_manager/webapp/device_api.py src/bpi_vif_manager/webapp/launcher.py tests/test_fleet_api.py tests/test_web_api.py tests/test_web_sim_routes.py && git commit -m "refactor(webapp): move device operations under /api/devices/{id} and add fleet routes"`

---

### Task 4: 监控采样 —— probe 解析、SQLite 存储、采样线程

**Files:**
- Create: `src/bpi_vif_manager/webapp/probes.py`
- Create: `src/bpi_vif_manager/webapp/monitor.py`
- Test: `tests/test_monitor.py`

**Interfaces:**
```python
# probes.py
@dataclass(frozen=True)
class ProbeTargets:
    dut: str = ""        # "" → 客户端网关（无线/有线分别取 DHCP 绑定，无线无绑定时留空，有线回退设备 host）
    wan: str = "223.5.5.5"; dns: str = "www.baidu.com"; http_url: str = ""
def parse_ping(text: str) -> tuple[float | None, float | None]   # (avg_rtt_ms, loss 0..1)
def parse_netdev(text: str) -> dict[str, tuple[int, int]]        # iface → (rx_bytes, tx_bytes)
def parse_station_dump(text: str) -> dict[str, float | int | None]
      # iw dev <iface> station dump → {"tx_rate": float Mbps, "rx_rate": float|None, "rssi": int dBm}
def build_batch_command(targets: ProbeTargets, clients: list[tuple[str, str]]) -> str
      # clients = [(iface, dut_addr)]；一个 shell 脚本：对每个 iface 输出 "@@IFACE"、
      # iw dev <iface> station dump（无线）、ping -I iface -c1 -W1 <dut>、
      # ping -I iface -c1 -W1 <wan>、（可选 dns/http）、末尾 "##NETDEV" + cat /proc/net/dev
def parse_batch_output(text: str) -> dict[str, dict]   # iface → {ping_dut_rtt, ping_dut_loss, ping_wan_rtt, ping_wan_loss, dns_ok, dns_ms, http_code, http_ms}
def probe_device(host: str, username: str, clients: list[tuple[str, str]], targets: ProbeTargets) -> dict[str, dict]
      # ssh_exec(host, username, ...)；任何异常 → {}（调用方记 None）
```
```python
# monitor.py
SAMPLE_COLUMNS = ("ts","device_id","device_host","device_name","client_type","index","iface","mac","state",
                  "tx_rate","rx_rate","rssi","ip","ping_dut_rtt","ping_dut_loss","ping_wan_rtt","ping_wan_loss",
                  "dns_ok","dns_ms","http_code","http_ms","rx_bps","tx_bps","rx_bytes","tx_bytes")

class MonitorStore:      # sqlite3, 默认 Path.home()/".bpi-fleet"/"monitor.sqlite"
    def __init__(self, path: Path | None = None) -> None
    def insert(self, rows: list[dict]) -> None
    def query(self, device_ids: list[str], start: float, end: float, bucket_s: float = 5.0) -> list[dict]
    def prune(self, now: float | None = None) -> dict      # {"raw_deleted": n}
    def get_meta(self, key: str, default: str = "") -> str
    def set_meta(self, key: str, value: str) -> None

class MonitorSampler(threading.Thread):
    def __init__(self, fleet, store: MonitorStore, interval_s: float = 5.0,
                 probe_fn: Callable[[str, str, list[tuple[str, str]], ProbeTargets], dict] | None = None) -> None
    def sample_once(self, now: float | None = None) -> list[dict]   # 可测；返回本轮写入的行
    def stop(self) -> None
    def run(self) -> None
```
- 采样行：wireless 行取自 `session.cached_vif_statuses()`，其 iface 用 `session.manager.get_vif_netdevs()[index]`（如 `phy1-sta0`）；wired 行取自 `session.cached_wired_statuses()`，其 iface 为 `f"wcl{index}"`；`state` 沿用 online/offline/disconnect；无线 `tx_rate/rx_rate/rssi` 来自 `parse_station_dump`（有线对应字段为 None）；`rx_bps/tx_bps` 由 `parse_netdev` 字节差分算（`/ 间隔秒`），首次无前值记 None；`rx_bytes/tx_bytes` 为累计值。
- 只采 scope 内且 `connected` 的会话；`probe_fn` 默认 `probes.probe_device`；探测异常或缺失 → probe 字段为 None（**不**改变 `state`）。
- 写库成功后 publish SSE `{"type": "monitor", "device_id": id, "rows": rows}`。
- `prune`：`samples` 中 `ts < now - 7d` 的按 60s 桶聚合进 `samples_1m` 后删除原文；`samples_1m` 中 `ts < now - 30d` 删除。`query(bucket_s >= 60)` 走 `samples_1m`，否则走 `samples`；返回行按 `ts, device_id, client_type, index` 排序。
- 定时线程 `run()`：`sample_once()` 用 `try/except` 包住整轮（绝不 crash），`_wake.wait(interval_s)`；`stop()` 置位并唤醒。

- [ ] **Step 1: 写失败测试** `tests/test_monitor.py`
  - `test_parse_ping_success`：`"rtt min/avg/max/mdev = 1.234/2.345/3.456/0.500 ms"` + `"0% packet loss"` → `(2.345, 0.0)`
  - `test_parse_ping_total_loss`：`"2 packets transmitted, 0 received, 100% packet loss"`（无 rtt 行）→ `(None, 1.0)`
  - `test_parse_netdev`：`"  eth0: 1000 10 0 0 0 0 0 0 2000 20 0 0 0 0 0 0"` → `{"eth0": (1000, 2000)}`
  - `test_insert_query_and_scope_filter(tmp_path)`：插 3 条两设备采样，`query([a], 0, 1e12)` 只回 a 的行且按 ts 升序
  - `test_query_bucket_aggregates`：同设备同客户端 12 个 5s 点（60s）→ `query(..., bucket_s=60)` 返回 1 行且 `rx_bps` 为均值
  - `test_prune_rolls_raw_to_1m_and_drops_old`：用 `now` 参数构造过期数据；`prune(now)` 后 `samples` 无过期行、`samples_1m` 有聚合行、30 天前的消失
  - `test_sampler_builds_rows_and_publishes`：假 session（有 `cached_vif_statuses`/`cached_wired_statuses` 与 `device_id`）、假 probe_fn 返回固定值 → `sample_once(now)` 行数正确、`ping_wan_loss==1.0` 时 `state` 仍是 `"online"`、EventBus 收到 `monitor` 事件且带 `device_id`
  - `test_sampler_probe_exception_does_not_kill`：probe_fn 抛异常 → `sample_once` 仍返回行且 probe 字段 None
  - `test_parse_station_dump`：`"signal:  \t-52 [-55, -58] dBm"` 与 `"tx bitrate: 866.7 MBit/s"` → `rssi == -52`、`tx_rate == 866.7`
- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_monitor.py -q` → ModuleNotFoundError
- [ ] **Step 3: 实现 probes.py / monitor.py**（`probe_device` 用 `ssh_utils.ssh_exec`；`build_batch_command` 用 `shlex.quote` 拼命令：逐 iface `echo @@<iface>` + `ping -I <iface> -c 1 -W 1 <addr>`，可选 `nslookup`/`curl -s -o /dev/null -w "%{http_code}" --interface <iface> --max-time 3 <url>`，最后 `echo ##NETDEV; cat /proc/net/dev`；解析 `@@` 分段与 `##NETDEV` 分段）
- [ ] **Step 4: 跑测试** — `uv run pytest tests/test_monitor.py -q` → PASS
- [ ] **Step 5: 提交** — `git add src/bpi_vif_manager/webapp/probes.py src/bpi_vif_manager/webapp/monitor.py tests/test_monitor.py && git commit -m "feat(webapp): add per-client probe parsing, monitor SQLite store and sampler"`

---

### Task 5: 监控 API、SSE 推送与启动接线

**Files:**
- Modify: `src/bpi_vif_manager/webapp/app.py`（fleet 级监控路由）
- Modify: `src/bpi_vif_manager/webapp/fleet.py`（持有 `monitor_store` / `sampler` / `monitor_config`）
- Modify: `src/bpi_vif_manager/webapp/launcher.py`（构造 `MonitorStore`、`MonitorSampler`，启动线程；shutdown 时 `stop()`）
- Test: `tests/test_monitor_api.py`

**Interfaces:**
- `GET /api/monitor/samples?devices=a,b&from=<epoch>&to=<epoch>&bucket=5` → `[Sample, …]`（缺省 from = now-300、to = now、bucket = 5；未知 device 过滤掉）
- `GET /api/monitor/config` → `{"interval_s": 5.0, "targets": {"dut": "", "wan": "223.5.5.5", "dns": "223.5.5.5", "http_url": ""}}`
- `POST /api/monitor/config` ← 同形状（`interval_s` 最小 1）；持久化到 `MonitorStore` meta（`monitor_config` JSON）；写回 `sampler.interval_s` 与 `sampler.targets`。
- `FleetManager` 增：`attach_monitor(store: MonitorStore, sampler: MonitorSampler) -> None`、`monitor_store` / `sampler` 属性（可为 None）。
- `launcher`：`store = MonitorStore(); sampler = MonitorSampler(fleet, store); fleet.attach_monitor(store, sampler); sampler.start()`；`_cleanup_and_stop` 里 `sampler.stop()`。

- [ ] **Step 1: 写失败测试** `tests/test_monitor_api.py`：`test_monitor_config_roundtrip`（POST 后 GET 相等，interval_s <1 被拒或钳制到 1）、`test_monitor_samples_endpoint_returns_inserted_rows`（直接 `store.insert` 后 GET 带 `devices=a` → 只回 a 行）、`test_monitor_samples_unknown_device_ignored`。
- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_monitor_api.py -q`
- [ ] **Step 3: 实现**（见接口）
- [ ] **Step 4: 跑测试** — `uv run pytest tests/test_monitor_api.py tests/test_fleet_api.py -q` → PASS
- [ ] **Step 5: 提交** — `git commit -am "feat(webapp): expose monitor config/samples API and wire sampler into launcher"`

---

### Task 6: 统一导出（采样 CSV + 事件 CSV）

**Files:**
- Create: `src/bpi_vif_manager/webapp/exporter.py`
- Modify: `src/bpi_vif_manager/webapp/app.py`（`POST /api/fleet/export`）
- Test: `tests/test_export.py`

**Interfaces:**
```python
# exporter.py
def sample_csv(rows: list[dict]) -> str      # 表头 = SAMPLE_COLUMNS + device_name
def summary_csv(rows: list[dict]) -> str     # 每 (device_id, client_type, index): samples, avg_rx_bps, avg_tx_bps, avg_rssi, disconnect_count, wan_ok_rate
def events_csv(events: list[dict]) -> str    # ts(ISO-ish epoch), device_id, level, text
def export_to_file(kind: str, content: str) -> Path   # ~/.bpi-fleet/exports/fleet-{kind}-{ts}.csv
```
- `POST /api/fleet/export` body `{"kind": "samples"|"events", "from": float, "to": float, "client_type": "all"|"wired"|"wireless"}` → job；samples 取 `monitor_store.query(scope_ids, from, to)`（`device_name` 用导出时 `fleet.get(id).name` 快照写入行）；events 取 `events.history()` 过滤 `type=="log"` 且 `device_id in scope` 且时间在范围内；结果 `{"path": str, "rows": int, "summary_path": str | None}`（samples 时同时写 `<name>.summary.csv`）。
- 导出为作用域动作：device_ids = `fleet.scope()` 快照（请求时取一次，避免中途变化）。

- [ ] **Step 1: 写失败测试** `tests/test_export.py`：`test_sample_csv_header_is_stable`（header 以 `SAMPLE_COLUMNS + ("device_name",)`）、`test_sample_csv_escapes_commas`（设备名含逗号被引号包裹）、`test_summary_groups_by_device_and_client`、`test_events_csv_filters_by_device`、`test_export_row_keeps_device_name_snapshot`（导出前把设备改名：导出结果仍用导出时刻的名字，`device_id` 不变）、`test_export_endpoint_writes_file`（TestClient 调 `/api/fleet/export` → job done → `Path(result["path"]).is_file()`）。
- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_export.py -q`
- [ ] **Step 3: 实现**（csv 用 `csv` 模块 + `io.StringIO`；`newline=""`；文件 UTF-8 带 BOM `utf-8-sig` 便于 Excel）
- [ ] **Step 4: 跑测试** — `uv run pytest tests/test_export.py -q` → PASS
- [ ] **Step 5: 提交** — `git add src/bpi_vif_manager/webapp/exporter.py tests/test_export.py && git commit -am "feat(webapp): add unified CSV export for samples and event logs"`

---

### Task 7: 全群仿真 fan-out（起跑时间戳）与抓包文件名设备标识

**Files:**
- Modify: `src/bpi_vif_manager/webapp/session.py`（抽出 `simulation_start(...) -> dict`、`simulation_stop(client_type) -> dict`、`capture_filename(device_id, band, ts)`）
- Modify: `src/bpi_vif_manager/webapp/app.py`（`POST /api/fleet/sim/start|stop`）
- Modify: `src/bpi_vif_manager/webapp/device_api.py`（原 `simulation/start` 路由改为调用 session 新方法）
- Test: `tests/test_fleet_sim.py`

**Interfaces:**
- `DeviceSession.simulation_start(self, client_type: str, url: str, rate_limit_mbps: float, indices: list[int] | Literal["all"]) -> dict`（把 `app.py` 现有 `simulation_start` 路由体原样搬入：lan_ip 检查、preflight、sim.start、日志；返回 `{"started": n, "queued": m}`）。
- `DeviceSession.simulation_stop(self, client_type: str) -> dict`。
- `capture_filename(device_id: str, band: str, ts: str) -> str` → `f"capture_{device_id[:6]}_{band}_{ts}.pcap"`；`capture_start`/`_spawn_capture` 用它。
- 路由：
  - `POST /api/fleet/sim/start` body `{client_type: "wired"|"wireless", url: str, rate_limit_mbps: float, indices: int[]|"all"}` →
    `fleet.fanout("fleet_sim_start", lambda s: {**s.simulation_start(...), "started_at": time.time()})`，返回 `{"job_id"}`；结果 `per_device[id].result.started_at` 为浮点时间戳。
  - `POST /api/fleet/sim/stop` body `{client_type}` → fanout，fn 调 `s.simulation_stop(client_type)`。

- [ ] **Step 1: 写失败测试** `tests/test_fleet_sim.py`：`test_fleet_sim_start_records_per_device_started_at`（假 session 的 `simulation_start` 返回 `{"started":1,"queued":0}` → 结果里 `started_at` 为 float、`started==1`；两台都记录）、`test_fleet_sim_stop_fans_out`、`test_capture_filename_includes_device_token`（`capture_filename("dev0123456789","2g","123") == "capture_dev012_2g_123.pcap"`）、`test_capture_filename_same_second_two_devices_differ`。
- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_fleet_sim.py -q`
- [ ] **Step 3: 实现**（搬路由体、加 fleet 路由、改文件名）
- [ ] **Step 4: 跑测试** — `uv run pytest tests/test_fleet_sim.py tests/test_web_api.py tests/test_web_sim_routes.py -q` → PASS
- [ ] **Step 5: 提交** — `git commit -am "feat(webapp): fleet simulation fan-out with per-device start timestamps; device-tagged capture filenames"`

**后端到此完成**（`uv run pytest -q` 全绿、`uv run ruff check src tests`）。前端三个新任务从零建模块，最后一步才切 `App.tsx`。

---

### Task 8: 前端基础层 —— 设备维度 API、SSE 类型、作用域状态、通道条与新外壳

**Files:**
- Create: `webui/src/fleet-api.ts`、`webui/src/scope.ts`、`webui/src/fleet-context.tsx`
- Create: `webui/src/components/ChannelStrip.tsx`、`NavRail.tsx`、`TopBar.tsx`、`FleetLogPanel.tsx`
- Modify: `webui/src/events.ts`、`webui/src/App.tsx`、`webui/src/styles.css`、`webui/src/theme.ts`
- 保留旧 `api.ts` 与旧组件不动（仍能过 tsc）；新代码不引用它们。

**Interfaces:**
```ts
// fleet-api.ts —— 每个设备级函数首参 deviceId，路径 /api/devices/${encodeURIComponent(deviceId)}/…
export interface DeviceState extends AppState { id: string; name: string; online: boolean }
export interface FleetState { devices: DeviceState[]; scope: string[]; language: 'en'|'zh' }
export function apiGetFleetState(): Promise<FleetState>
export function apiSetScope(ids: string[]): Promise<string[]>
export function apiAddDevice(i: {host:string;username:string;password:string;name?:string}): Promise<DeviceState>
export function apiUpdateDevice(id: string, i: Partial<{host:string;username:string;password:string;name:string}>): Promise<DeviceState>
export function apiTestConnection(i: {host:string;username:string;password:string}): Promise<JobInfo>
export function apiRemoveDevice(id: string): Promise<JobInfo>
export function apiConnect(deviceId: string): Promise<JobInfo>            // 无 body
export function apiDisconnect(deviceId: string): Promise<unknown>
export function apiGetDeviceState(deviceId: string): Promise<AppState>
export function apiGetSystemInfo(deviceId: string): Promise<SystemInfoData>
export function apiSetFan(deviceId, mode): Promise<unknown>
export function apiSetLanIp(deviceId, ip): Promise<JobInfo>
export function apiInstallPackages(deviceId, files: File[]): Promise<JobInfo>
export function apiScan(deviceId, radioName): Promise<JobInfo>
export function apiCreateVifs(deviceId, payload): Promise<JobInfo>
export function apiDeleteVifs(deviceId, payload): Promise<JobInfo>
export function apiReconnectVifs(deviceId, indices: number[]): Promise<JobInfo>
export function apiRefreshVifs(deviceId): Promise<{vif_indices: Record<string, number[]>}>
export function apiGetVifStatus(deviceId): Promise<VifStatus[]>
export function apiCreateWired(deviceId, count, vlanId?): Promise<JobInfo>
export function apiDeleteWired(deviceId, payload): Promise<JobInfo>
export function apiRefreshWired(deviceId): Promise<WiredClientStatus[]>
export function apiGetWiredStatus(deviceId): Promise<WiredClientStatus[]>
export function apiSetPollInterval(deviceId, target: 'vif'|'wired', seconds): Promise<unknown>
export function apiStartCapture(deviceId, saveDir, bands): Promise<unknown>
export function apiStopCapture(deviceId, payload): Promise<unknown>
export function apiGetCaptureStatus(deviceId): Promise<CaptureStatus[]>
export function apiStartSimulation(deviceId, payload): Promise<{started:number; queued:number}>
export function apiStopSimulation(deviceId, clientType): Promise<{stopped:number}>
export function apiGetSimulationStatus(deviceId, clientType): Promise<SimStatus>
export function apiDeleteSimulationRow(deviceId, index, clientType): Promise<{deleted:boolean}>
```
- `scope.ts`（纯函数，无 React）：
```ts
export interface ScopeState { ids: string[]; restore: string[] | null }
export const emptyScope: ScopeState
export function toggleDevice(s: ScopeState, id: string): ScopeState
export function soloDevice(s: ScopeState, id: string): ScopeState   // ids==[id] 时再次调用 → 恢复 restore
export function pruneScope(s: ScopeState, allIds: string[]): ScopeState
export function selectAll(s: ScopeState, allIds: string[]): ScopeState    // restore = null
export function selectOnline(s: ScopeState, onlineIds: string[]): ScopeState
```
- `fleet-context.tsx`：`FleetProvider` + `useFleet()`：`{ fleet, scope, toggle(id), solo(id), selectAll(), selectOnline(), device(id), scoped: DeviceState[], connectedIds: string[], refresh(), lastSimConfig, setLastSimConfig }`。挂载时 `apiGetFleetState()` → 订阅 SSE：`state` 更新该 device；`scope` 直接 set ids；`fleet` 触发 refresh。所有 scope 变更后 `void apiSetScope(next.ids)`。
- `events.ts`：每个 per-device 事件接口加 `device_id?: string`；新增 `ScopeEvent {type:'scope'; ids:string[]}`、`FleetEvent {type:'fleet'}`、`MonitorEvent {type:'monitor'; device_id:string; rows: Record<string,unknown>[]}`；`SseEvent` 联合加三者。
- `ChannelStrip.tsx`（K1）：横向滚动通道列表（每通道 148px：灯 + 等宽 IP + 10 段电平 + 两行读数 + `独奏`/`关闭` 按钮）+ 右侧吸边主控（`全部` `仅在线`）+ `＋添加`（导航到 devices 页）。通道状态灯：offline 灰、有运行中仿真 琥珀、其他在线 绿。离线通道「独奏」禁用、读数区显示 `重试连接`（调 `apiConnect(id)`）；通道 hover 用 title/Tooltip 显示 `name`、客户端数、最后状态（system info 抓到后追加温度/版本）。
- `NavRail.tsx`：8 项（overview, devices, wireless, wired, simulation, monitor, capture, logs），底部语言/主题/退出。
- `TopBar.tsx`：品牌 `BPI · FLEET`、`▶ 全群仿真`/`⏹ 停止`/`⬇ 导出日志`、在线计数、时钟；动作按钮的实现在 Task 11/13 接入，本任务先渲染禁用或跳转。
- `App.tsx`：新外壳 `<FleetProvider>` → `<ConfigProvider(theme)>` → 顶条 + 左栏 + 主区（通道条 + 页面占位）+ 日志面板；页面区本任务先放占位 `<div data-placeholder="overview"/>` 等，Task 9+ 逐个替换。
- `styles.css` / `theme.ts`：新增 token（dark：`--ink:#0A1214 --panel:#0F1B1F --panel-2:#14262C --line:#1F353D --text:#CFE0E4 --dim:#7E969C --amber:#FFB020 --green:#3FDC97 --red:#FF6262 --cyan:#56C8E8`；light 由同一组派生）；AntD `colorPrimary` = amber、圆角 6；保留 `html[data-theme]` 机制。

- [ ] **Step 1: 写 `scope.ts` 与类型层**（无测试运行器 → 用 `pnpm -C webui typecheck` 作门禁）
- [ ] **Step 2: 写 fleet-api / fleet-context / ChannelStrip / NavRail / TopBar / FleetLogPanel**
- [ ] **Step 3: 重写 App.tsx 为新外壳，页面占位**
- [ ] **Step 4: 验证** — `pnpm -C webui typecheck` 与 `pnpm -C webui build` 均通过；`uv run bpi-vif-manager-web --no-browser --port 8899` 手工看外壳（无控制台报错、通道条按 fleet state 渲染、独奏/关闭同步 `POST /api/fleet/scope`）
- [ ] **Step 5: 提交** — `git add webui/src && git commit -m "feat(webui): fleet API, global scope, channel strip and K1 shell"`

---

### Task 9: 设备页（含系统详情）与总览页

**Files:**
- Create: `webui/src/components/DevicesTab.tsx`、`DeviceDetail.tsx`、`OverviewTab.tsx`
- Modify: `webui/src/App.tsx`、`webui/src/i18n/translations.ts`、`webui/src/styles.css`

**Interfaces:**
- `DevicesTab`：表格（灯 / host / name / 客户端数 / 在线 / 操作：测试连接·编辑·断开·移除·设为独奏）；`＋添加路由器` 打开 Modal（host、用户名默认 root、密码、名称；`测试连接` 按钮调 `apiTestConnection` 展示 job 成功/失败；`保存` 调 `apiAddDevice`）。移除用 `Modal.confirm`：文案明确"将删除该设备上的全部虚拟有线/无线客户端，无法撤销"，确认后 `apiRemoveDevice` 并展示 job 结果。
- `DeviceDetail({deviceId})`：把现 `SystemTab.tsx` 的全部内容（系统信息轮询 5s、风扇、LAN IP 变更、装包）改为以 `deviceId` 为参、用 fleet-api；从 `DevicesTab` 行点击或"详情"按钮打开（抽屉/内嵌均可）。
- `OverviewTab`：全群统计（在线设备 X/Y、客户端总数、仿真中设备数）+ 最近事件流（取 FleetLogPanel 的日志数据或 context 暴露的 `logs`）+ 快捷按钮（去设备页、去监控页）。K3 谱带在 Task 12 加。
- 新增 i18n key 至少覆盖：`nav_devices` `dev_add` `dev_host` `dev_name` `dev_test` `dev_remove` `dev_remove_confirm` `dev_online` `dev_offline` `scope_all` `scope_online` `ch_solo` `ch_off` `ch_add` `top_sim_start` `top_sim_stop` `top_export` 等（zh/en 都要）。

- [ ] **Step 1: DevicesTab + DeviceDetail + OverviewTab 实现**（复用 SystemTab 的表单校验与文案 key）
- [ ] **Step 2: 接入 App**：`devices` → `<DevicesTab/>`，`overview` → `<OverviewTab/>`
- [ ] **Step 3: 验证** — `pnpm -C webui typecheck && pnpm -C webui build`；跑起来：添加设备（用假 host 看错误是否可读）、移除弹窗出现清理警告
- [ ] **Step 4: 提交** — `git add webui/src && git commit -m "feat(webui): device management page with persisted credentials and overview"`

---

### Task 10: 无线 / 有线功能页迁移到作用域

**Files:**
- Rewrite: `webui/src/components/WirelessTab.tsx`、`WiredTab.tsx`
- Create: `webui/src/fleet-run.ts`（`runAcross<T>(ids, fn, concurrency=4): Promise<{id,ok,value?,error?}[]>`，用 `Promise.allSettled` 按批 4 并发）
- Modify: `webui/src/components/ScanPanel.tsx`、`ClientTable.tsx`（改为按 deviceId 驱动）或内联进 WirelessTab；`App.tsx`
- Delete (when unused): `SideRail.tsx`、`SystemTab.tsx` 及旧 `app-context.ts` 引用

**Interfaces:**
- `runAcross<T>(ids: string[], fn: (id: string) => Promise<T>, concurrency = 4): Promise<{id: string; ok: boolean; value?: T; error?: string}[]>`（按批执行，单台失败不抛）；UI 收到结果后在页面顶部显示 `成功 n / 失败 m` 并列出失败设备。
- `WirelessTab`：监听 SSE `vifs`（按 `event.device_id` upsert）→ 合并 `scoped` 设备的行（表加"设备"列，带设备短色条）。表内勾选行按设备分组 → `删除所选`/`重连` 用 `runAcross` 调各设备 API（每台传入自己的 indices 子集）；`全部删除` 同理 `{all:true}`。扫描面板只在 `scoped.length === 1` 时显示；多于 1 台时显示提示"扫描与创建需要先独奏一台设备"并列出可点通道（提示用户点通道条独奏）。创建表单同样需 `scoped.length === 1`。
- `WiredTab`：创建表单（数量/VLAN）为作用域动作 → `runAcross(scopedIds, id => apiCreateWired(id, count, vlanId))`；表合并 wired 事件带 device 列；删除/刷新用 runAcross。
- 行数 >200 的两个客户端表开启 AntD Table `virtual`（配合 `scroll={{y: 560}}`），列不一次渲染全部行。
- 轮询间隔：改为作用域动作（`apiSetPollInterval` 对每台）或保留在单台详情处 — 选择：在表工具栏放 `轮询间隔` 输入，按 `runAcross` 下发。

- [ ] **Step 1: 写 `fleet-run.ts`**
- [ ] **Step 2: 重写 WirelessTab（含表与扫描面板）**
- [ ] **Step 3: 重写 WiredTab**
- [ ] **Step 4: 接入 App，删除死代码**
- [ ] **Step 5: 验证** — `pnpm -C webui typecheck && pnpm -C webui build`；手工：多台 scope 时扫描区出现提示；独奏一台后可扫描/创建
- [ ] **Step 6: 提交** — `git commit -am "feat(webui): scope-aware wireless and wired client pages"`

---

### Task 11: 仿真页（全群配置 + 起跑时间）与抓包页

**Files:**
- Create: `webui/src/components/SimulationTab.tsx`
- Rewrite: `webui/src/components/CaptureTab.tsx`
- Modify: `webui/src/fleet-api.ts`（`apiFleetSimStart(payload): Promise<JobInfo>`、`apiFleetSimStop(clientType): Promise<JobInfo>`）、`fleet-context.tsx`（`lastSimConfig` + `setLastSimConfig`，`localStorage` 键 `bpi-fleet-last-sim`）
- Modify: `webui/src/components/TopBar.tsx`、`App.tsx`

**Interfaces:**
- `SimulationTab`：表单（客户端类型 wired/wireless、URL 默认取 `downloadPresets` 第一项、每客户端限速 Mbps）→ `apiFleetSimStart({client_type, url, rate_limit_mbps, indices: 'all'})`；结果按设备展示（设备、状态 done/error、started、queued、`started_at` 本地时间 HH:mm:ss.SSS）；监听 `sim-progress`（带 `device_id`）聚合每台 `running/rows`；提供停止 `apiFleetSimStop(client_type)`。成功启动后 `setLastSimConfig(cfg)`。
- `TopBar`：`开始仿真` → 有 `lastSimConfig` 则直接 `apiFleetSimStart`，否则跳到 simulation 页；`停止仿真` → `apiFleetSimStop(lastSimConfig.client_type)`；`导出日志` → 跳到 logs 页。
- `CaptureTab`：保留信道/带宽/保存目录选择；每设备状态表（设备列 + `apiGetCaptureStatus(id)` 合并 + SSE `capture-stats` 带 device_id）；开始 = `runAcross(scopedIds, id => apiStartCapture(id, saveDir, bands))`；停止（单 iface 或 all）同样 runAcross；保存目录共用 PC 本地路径（沿用现有 DirPicker）。
- 仿真进度表显示：设备 | 客户端数 | 状态 | 速率合计 | 起跑时间。

- [ ] **Step 1: SimulationTab + fleet sim api 接线**
- [ ] **Step 2: TopBar 三按钮接线**
- [ ] **Step 3: CaptureTab 作用域化**
- [ ] **Step 4: 验证** — `pnpm -C webui typecheck && pnpm -C webui build`
- [ ] **Step 5: 提交** — `git commit -am "feat(webui): fleet simulation orchestration with start timestamps and scope-aware capture page"`

---

### Task 12: 监控页（实时图表）与总览页 K3 谱带

**Files:**
- Create: `webui/src/components/MonitorTab.tsx`
- Create: `webui/src/components/charts/Sparkline.tsx`、`LineChart.tsx`（纯 SVG，无依赖）
- Modify: `webui/src/fleet-api.ts`（`MonitorSample` 类型 + `apiGetMonitorSamples(params)` + `apiGetMonitorConfig()` + `apiSetMonitorConfig(cfg)`）
- Modify: `webui/src/components/OverviewTab.tsx`（K3 谱带）
- Modify: `webui/src/events.ts`（已加 `MonitorEvent`）

**Interfaces:**
```ts
export interface MonitorSample {
  ts: number; device_id: string; client_type: 'wired'|'wireless'; index: number; iface: string; mac: string;
  state: string; tx_rate: number|null; rx_rate: number|null; rssi: number|null; ip: string;
  ping_dut_rtt: number|null; ping_dut_loss: number|null; ping_wan_rtt: number|null; ping_wan_loss: number|null;
  dns_ok: boolean|null; dns_ms: number|null; http_code: number|null; http_ms: number|null;
  rx_bps: number|null; tx_bps: number|null; rx_bytes: number|null; tx_bytes: number|null;
}
```
- `MonitorTab`：挂载时 `apiGetMonitorSamples({devices: scopedIds, from: Date.now()/1000 - 1800, to: Date.now()/1000, bucket: 5})` 载入历史窗口；订阅 SSE `monitor`，按 `device_id in scoped` 追加并只保留最近 30 分钟（超过就丢弃），按 `ts` 排序。
- 顶部三块图表：全群协商速率合计（`tx_rate` 求和折线）、公网时延/丢包（均值线 + loss 第二 y 值）、连通健康度（不重复计：最近窗口内该客户端 `ping_dut_loss < 1` 且 `ping_wan_loss < 1` 的占比）。全部按作用域过滤；图表组件接受 `{points: {x:number;y:number|null}[]}`。
- 明细表：设备、客户端（类型+index）、状态、协商速率、RSSI、时延、连通性三格（DUT/公网/DNS：✓ / ✗ / —）、累计流量、30 分钟迷你 sparkline；行展开显示该客户端大图。
- 监控配置表单（目标 DUT/公网/DNS/HTTP、采样间隔）→ `apiSetMonitorConfig`。
- Overview K3 谱带：从 monitor 事件/历史取最近数据，按客户端画 SVG 折线轨迹（每个设备一个括号；括号点击 = 切换该设备 scope——复用 `useFleet().toggle`）；无数据时显示"暂无监控数据"。

- [ ] **Step 1: charts 组件（Sparkline、LineChart）**
- [ ] **Step 2: MonitorTab 数据订阅 + 表格**
- [ ] **Step 3: 三张聚合图表 + 配置表单**
- [ ] **Step 4: OverviewTab 谱带**
- [ ] **Step 5: 验证** — `pnpm -C webui typecheck && pnpm -C webui build`；用假数据（或直接 `store.insert` 造几条）确认曲线渲染
- [ ] **Step 6: 提交** — `git commit -am "feat(webui): realtime monitor page with SVG charts and fleet trace band"`

---

### Task 13: 日志导出页、i18n 清理与最终验证

**Files:**
- Create: `webui/src/components/LogsTab.tsx`
- Modify: `webui/src/fleet-api.ts`（`apiFleetExport(payload): Promise<JobInfo>`）
- Modify: `webui/src/i18n/translations.ts`（补齐全部新 key）
- Delete: `webui/src/components/SideRail.tsx`、`SystemTab.tsx`、`SimPanel.tsx`、`ScanPanel.tsx`、`ClientTable.tsx`（若已内联）、`webui/src/app-context.ts`（若不再被引用）；清理 `api.ts` 中不再被引用的旧函数（保留 `AppState` 等共享类型，或在 fleet-api 中 re-export）
- Modify: `src/bpi_vif_manager/webapp/i18n.py` 若新增后端日志 key

**Interfaces:**
- `LogsTab`：表单 `kind`（采样明细 / 客户端汇总 / 事件流水）、时间范围（起止 `DatePicker`）、客户端类型（全部/有线/无线）→ `apiFleetExport({kind:'samples'|'events', from, to, client_type})` → 展示 job 结果路径（可点击复制）；说明"范围 = 当前作用域"。
- i18n：`translations.ts` zh/en 表齐全（`scripts` 无校验）；人工核对新页面无裸 key。
- 死代码清理后 `pnpm -C webui typecheck` 必须通过（TS 会报未用 import 只有在 tsconfig noUnused 时才有; 检查引用）。

- [ ] **Step 1: LogsTab + apiFleetExport**
- [ ] **Step 2: i18n 补齐（zh/en 双向）**
- [ ] **Step 3: 删除死代码并清理 import**
- [ ] **Step 4: 全量验证** — `uv run pytest -q`；`uv run ruff check src tests`；`pnpm -C webui typecheck`；`pnpm -C webui build`；`uv run python -c "from packaging.build_exe import integrate_frontend; integrate_frontend()"`（把 `webui/dist` 同步到 `webapp/static`）；启动 `uv run bpi-vif-manager-web --no-browser --port 8899` 冒烟：新外壳、通道条、添加设备表单、各页可达、无 console error
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat(webui): log export page, i18n and cleanup; rebuild static bundle"`
