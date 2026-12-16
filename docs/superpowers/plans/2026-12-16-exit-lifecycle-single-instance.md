# exe 生命周期与单实例 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 `_MEI` 生命周期严格等于进程生命周期、进程生命周期等于"用户确认关闭"：双击复用已有实例、关标签页经确认后自动恢复 BPi 并退出、启动清扫无主 `_MEI`。

**Architecture:** 后端在 `create_app` 里挂 `ShutdownGuard`（宽限倒计时 + SSE 在线计数），`/api/goodbye` 触发、`/api/hello` 与 `/api/ping` 取消；退出复用 `/api/shutdown` 现有清理链路。`single_instance.py` 提供实例探测与 `_MEI` 清扫，`launcher.main()` 建服务前先复用/清扫。前端 `beforeunload` 弹原生确认框、`pagehide` 发信标，并加一次性关闭提示条。

**Tech Stack:** Python 3.12 / FastAPI / uvicorn / threading；React 18 + TypeScript + antd（vite）；pytest（fastapi TestClient + monkeypatch）；PyInstaller 6.22 onefile。

**Spec:** `docs/superpowers/specs/2026-12-16-exit-lifecycle-single-instance-design.md`

## Global Constraints

- 只绑 127.0.0.1；新端点不加鉴权，响应沿用 `ok(...)` 封装（`{"ok": true, "data": {...}}`）。
- 退出清理语义不变：设备清理仅在 `session.shutdown()`（残留 VIF / wcl_* 有线客户端 / wan 标记），且只在用户确认过之后触发。
- `runtime_tmpdir="."`（`packaging/bpi-web.spec:67`）保持不变。
- 新增 UI 文案必须 en/zh 双语（`webui/src/i18n/translations.ts`）。
- Python 代码过 `ruff check` 与 `ruff format --check`（line-length 100、target py310）；前端过 `tsc --noEmit`。
- 测试命令：`.build-venv\Scripts\python.exe -m pytest tests/ -q`（README 的 `uv run pytest` 在本机不可用：无 uv）。
- 前端命令：`pnpm typecheck && pnpm build`（本 harness 用 `load_workspace_dependencies` 返回的 node/pnpm 路径执行；`webui/dist` → `webapp/static` 的复制由 `packaging/build_exe.py` 完成，`static/` 在版本库内需随产物提交）。

## Review Focus

1. F5 刷新在宽限期内重连必须取消退出，否则刷一次新就退出并恢复设备 → Task 2 `test_client_connect_cancels_pending`。
2. 多标签页关掉其中一个不得退出（其余 SSE 仍在线） → Task 2 `test_active_client_blocks_fire`。
3. 宽限期内再次双击 exe（`/api/ping` 到达）必须取消退出并复用，不能"刚想继续用就退了" → Task 2 `test_ping_cancels_pending` + Task 3 `test_reuse_opens_browser_and_skips_server`。
4. 启动清扫绝不删除活着的实例文件夹、遇文件锁不得抛错 → Task 1 `test_sweep_skips_locked_dirs`。
5. 任何脚本化启动（自动化烟测等）必须显式传 `--port` 才不受复用逻辑影响 → Task 3 `test_explicit_port_skips_probe`。

---

### Task 1: `single_instance.py` — 实例探测与 `_MEI` 清扫

**Files:**
- Create: `src/bpi_vif_manager/webapp/single_instance.py`
- Test: `tests/test_single_instance.py`

**Interfaces (Produces):**
- `APP_ID: Final[str] = "bpi-vif-manager-web"`
- `INSTANCE_PORT_RANGE: Final = range(8765, 8785)`（与 `find_free_port(host, 8765, tries=20)` 一致）
- `probe_instance(host: str, port: int, timeout: float = 0.4) -> bool`
- `find_running_instance(host: str, ports: Iterable[int] = INSTANCE_PORT_RANGE) -> str | None`（返回 `http://host:port`）
- `sweep_stale_mei_dirs(directory: Path) -> list[str]`（返回被删除的目录名）

- [ ] **Step 1: 环境准备 + 基线**

```
.build-venv\Scripts\python.exe -m pip install pytest httpx ruff -i https://mirrors.aliyun.com/pypi/simple
.build-venv\Scripts\python.exe -m pytest tests/ -q
```
记录与本改动无关的既有失败（若有），后续全量回归以"无新增失败"为线。

- [ ] **Step 2: 写失败测试**（`tests/test_single_instance.py`）

```python
def test_probe_true_and_url_on_matching_identity(...)   # HTTPServer 起 /api/ping 返回 {"ok":true,"data":{"app":"bpi-vif-manager-web"}}
                                                        # probe_instance("127.0.0.1", port) is True
                                                        # find_running_instance("127.0.0.1", [port]) == f"http://127.0.0.1:{port}"
def test_probe_false_on_other_identity(...)             # {"ok":true,"data":{"app":"other"}} -> False；find_running_instance -> None
def test_probe_false_when_refused(...)                  # 已关闭端口 -> False，不抛异常
def test_sweep_removes_unlocked_mei_dirs(...)           # tmp_path 建 _MEIdead/、keepme/ -> 返回 ["_MEIdead"]，keepme 仍在
def test_sweep_skips_locked_dirs(...)                   # monkeypatch shutil.rmtree 对 _MEIlive 抛 PermissionError
                                                        # -> 返回不含 _MEIlive，不抛错
```

- [ ] **Step 3: 运行确认失败**

Run: `.build-venv\Scripts\python.exe -m pytest tests/test_single_instance.py -q`
Expected: FAIL（ImportError: no module named `single_instance`）

- [ ] **Step 4: 实现 `single_instance.py`**

探测用 stdlib `urllib.request.urlopen(f"http://{host}:{port}/api/ping", timeout=timeout)` + `json` 解析，校验 `data.app == APP_ID`；`OSError / ValueError / JSONDecodeError` 一律返回 `False`。清扫遍历 `directory.glob("_MEI*")`（仅目录），`shutil.rmtree(p)` 包在 `try/except OSError` 里，失败即跳过。

- [ ] **Step 5: 运行确认通过 + lint**

Run: `.build-venv\Scripts\python.exe -m pytest tests/test_single_instance.py -q` → PASS；`.build-venv\Scripts\python.exe -m ruff check src/ tests/` 与 `... -m ruff format --check src/ tests/` → 通过。

- [ ] **Step 6: Commit**

```bash
git add src/bpi_vif_manager/webapp/single_instance.py tests/test_single_instance.py
git commit -m "feat: instance probe and stale _MEI sweep helpers"
```

---

### Task 2: `ShutdownGuard` + `/api/ping` `/api/hello` `/api/goodbye` + SSE 计数

**Files:**
- Create: `src/bpi_vif_manager/webapp/shutdown_guard.py`
- Modify: `src/bpi_vif_manager/webapp/app.py`（`create_app` 内：提取 `_cleanup_and_stop()`、新增三路由、`/api/events` 的 `gen()` 计数）
- Test: `tests/test_shutdown_guard.py`（单元）+ `tests/test_web_api.py` 追加路由用例

**Interfaces:**
- Consumes: Task 1 `APP_ID`
- Produces:
  - `ShutdownGuard(on_shutdown: Callable[[], None], grace: float = 10.0)`：方法 `client_connected() -> None`、`client_disconnected() -> None`、`schedule() -> None`、`cancel() -> None`；只读属性 `active_clients -> int`
  - 路由（均在请求时从 `app.state.shutdown_guard` 取实例，便于测试替换）：
    - `GET /api/ping` → `ok({"app": APP_ID})`，并 `guard.cancel()`
    - `POST /api/hello` → `ok({"hello": True})`，并 `guard.cancel()`
    - `POST /api/goodbye` → `ok({"scheduled": True})`，并 `guard.schedule()`

- [ ] **Step 1: 写失败的单元测试**（`tests/test_shutdown_guard.py`，`grace=0.05`，用 `threading.Event` 轮询 ≤1s）

```python
def test_goodbye_fires_after_grace(...)      # schedule() -> Event 等到；on_shutdown 恰好调用一次
def test_cancel_prevents_fire(...)           # schedule()+cancel() -> sleep(0.2) 未调用
def test_client_connect_cancels_pending(...) # schedule()+client_connected() -> 未调用（F5 重连场景）
def test_active_client_blocks_fire(...)      # client_connected()+schedule() -> 未调用；
                                             # client_disconnected()+schedule() -> 调用（多标签场景）
def test_clients_floor_at_zero(...)          # 连续两次 client_disconnected() 后 active_clients == 0
```

- [ ] **Step 2: 写失败的路由测试**（`tests/test_web_api.py` 追加；`make_client(monkeypatch)` 后替换 `client.app.state.shutdown_guard = ShutdownGuard(fake, grace=0.05)`）

```python
def test_ping_identity_cancels_pending(...)  # GET /api/ping -> data.app == APP_ID；schedule 后 GET -> 不触发
def test_hello_cancels_pending(...)          # POST /api/hello -> schedule 后调用即取消
def test_goodbye_schedules_fire(...)         # POST /api/goodbye -> Event 等到
def test_shutdown_route_still_stops(...)     # POST /api/shutdown 仍返回 {"stopping": True} 且 on_shutdown_hook 被调用
```

- [ ] **Step 3: 运行确认失败**

Run: `.build-venv\Scripts\python.exe -m pytest tests/test_shutdown_guard.py tests/test_web_api.py -q`
Expected: FAIL（ImportError / 路由 404）

- [ ] **Step 4: 实现 `shutdown_guard.py`**

`threading.Timer`（`daemon = True`）实现宽限期；`schedule()` 取消旧计时器再起新的（重置窗口）；`_fire()` 在锁内判断 `active_clients == 0` 才在锁外调用 `on_shutdown`；`client_connected()` 计数 +1 并 `cancel()`，`client_disconnected()` 计数 -1（下限 0）。

- [ ] **Step 5: 改 `app.py` 接线**

把现 `/api/shutdown` 的 `_run` 提取为闭包 `_cleanup_and_stop()`（`try: session.shutdown() finally: hook = getattr(app.state, "on_shutdown_hook", None); hook and hook()`）；`/api/shutdown` 改为 `threading.Thread(target=_cleanup_and_stop, daemon=True).start()` 后返回 `ok({"stopping": True})`；`ShutdownGuard(_cleanup_and_stop)` 赋给 `app.state.shutdown_guard`；新增三路由（签名见 Interfaces）；`/api/events` 的 `gen()` 开头 `guard.client_connected()`，`finally` 里 `guard.client_disconnected()`（紧挨 `session.events.unsubscribe(q)`）。`guard` 从 `app.state.shutdown_guard` 动态读取。

- [ ] **Step 6: 运行确认通过 + 全量回归**

Run: `.build-venv\Scripts\python.exe -m pytest tests/ -q` → 无新增失败；`ruff check` / `ruff format --check` 通过。

- [ ] **Step 7: Commit**

```bash
git add src/bpi_vif_manager/webapp/shutdown_guard.py src/bpi_vif_manager/webapp/app.py tests/test_shutdown_guard.py tests/test_web_api.py
git commit -m "feat: goodbye/hello/ping shutdown guard with SSE client counting"
```

---

### Task 3: `launcher` 复用 + 清扫 + `--port` 语义

**Files:**
- Modify: `src/bpi_vif_manager/webapp/launcher.py`（`main()`：`--port` 默认 `None`、复用块、清扫块）
- Test: `tests/test_launcher_lifecycle.py`

**Interfaces:**
- Consumes: Task 1 `find_running_instance / sweep_stale_mei_dirs / INSTANCE_PORT_RANGE`；`bpi_vif_manager.webapp.localfs.tool_folder()`
- Produces: CLI 语义 —— 未显式传 `--port` 时先探测复用（命中则开浏览器/打印 URL 后返回）；`frozen` 启动先清扫 `tool_folder()` 下的 `_MEI*`

- [ ] **Step 1: 写失败测试**（`tests/test_launcher_lifecycle.py`，monkeypatch `launcher.find_running_instance`、`launcher._open_browser`、`launcher.sweep_stale_mei_dirs`、`launcher.tool_folder`、`launcher.uvicorn.Server`）

```python
def test_reuse_opens_browser_and_skips_server(...)  # probe -> "http://127.0.0.1:8765"；main([]) 返回；
                                                    # _open_browser 收到该 URL；Server 构造即抛证明未起服务
def test_explicit_port_skips_probe(...)             # probe 替换为 raise；main(["--port","9123","--url-only"])
                                                    # 正常返回并打印含 9123 的 URL
def test_url_only_prints_existing_url(...)          # probe -> 现有 URL；main(["--url-only"]) 打印现有 URL（capsys）
def test_sweep_only_when_frozen(...)                # monkeypatch.setattr(sys,"frozen",True,raising=False) 时
                                                    # sweep(tool_folder()) 被调；不设 frozen 时不被调
def test_no_instance_starts_server(...)             # probe -> None；fake Server.run() 被执行（--no-browser）
```

- [ ] **Step 2: 运行确认失败**

Run: `.build-venv\Scripts\python.exe -m pytest tests/test_launcher_lifecycle.py -q`
Expected: FAIL（断言失败：现在每次启动都起新实例）

- [ ] **Step 3: 实现 `launcher.main()` 三处改动**

1. `--port` 的 `default` 改为 `None`；`preferred = args.port if args.port is not None else 8765`，`find_free_port(args.host, preferred)`。
2. 复用块（`find_free_port` 之前）：
```python
if args.port is None:
    existing = find_running_instance(args.host)
    if existing:
        if args.no_browser or args.url_only:
            print(existing)
        else:
            _open_browser(existing)
        return
```
3. 清扫块（`_ensure_logging()` 之后）：
```python
if getattr(sys, "frozen", False):
    sweep_stale_mei_dirs(tool_folder())
```

- [ ] **Step 4: 运行确认通过 + lint**

Run: `.build-venv\Scripts\python.exe -m pytest tests/test_launcher_lifecycle.py -q` → PASS；全量 `pytest tests/ -q` 无新增失败；`ruff check` / `format --check` 通过。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/launcher.py tests/test_launcher_lifecycle.py
git commit -m "feat: single-instance reuse and stale _MEI sweep on startup"
```

---

### Task 4: webui 关闭生命周期（beforeunload + goodbye 信标 + hello + 提示条）

**Files:**
- Modify: `webui/src/api.ts`（新增 `apiHello(): Promise<unknown>`、`apiGoodbye(): void`）
- Create: `webui/src/lifecycle.ts`（`registerLifecycle(): void`）
- Create: `webui/src/components/CloseHintBanner.tsx`
- Modify: `webui/src/main.tsx`（调 `registerLifecycle()`）、`webui/src/App.tsx`（顶部挂 `<CloseHintBanner />`）
- Modify: `webui/src/i18n/translations.ts`（`close_hint`、`close_hint_ok`）
- 产物（Task 5 复制入库）: `webui/dist/` → `src/bpi_vif_manager/webapp/static/`

**Interfaces:**
- Consumes: Task 2 的 `POST /api/hello`、`POST /api/goodbye`
- Produces: `apiHello()`, `apiGoodbye()`, `registerLifecycle()`

（本任务无 JS 测试框架——`webui` 只有 `tsc --noEmit` 与 `vite build`——可检查结果为类型检查/构建通过，行为由 Task 5 手工验收覆盖。）

- [ ] **Step 1: `api.ts` 两个函数**

`apiHello(): Promise<unknown>` = 现有 `post('/api/hello')` 风格；`apiGoodbye(): void` —— `navigator.sendBeacon('/api/goodbye', '')` 可用则用，否则 `void fetch('/api/goodbye', { method: 'POST', keepalive: true })`。

- [ ] **Step 2: `lifecycle.ts`**

`registerLifecycle()`：`window.addEventListener('beforeunload', e => { e.preventDefault(); e.returnValue = ''; })`（触发浏览器原生确认框）；`window.addEventListener('pagehide', () => apiGoodbye())`；注册时 `void apiHello()` 一次。

- [ ] **Step 3: `CloseHintBanner.tsx` + 文案**

antd `Alert`，`localStorage['bpi-close-hint-dismissed']` 未置位时显示，点「知道了」置位并消失。文案（en/zh）：`close_hint` = "Closing this tab exits the tool and restores the BPi (a confirm dialog will appear)." / "关闭浏览器标签页将退出工具并恢复 BPi（会先弹出确认框）"；`close_hint_ok` = "Got it" / "知道了"。

- [ ] **Step 4: 接线**

`main.tsx` 调 `registerLifecycle()`；`App.tsx` 渲染 `<CloseHintBanner />`。

- [ ] **Step 5: 验证**

Run: `pnpm typecheck && pnpm build`（`webui/` 下）→ 两者 exit 0，`webui/dist/` 产出新 bundle。

- [ ] **Step 6: Commit**

```bash
git add webui/src
git commit -m "feat: tab-close lifecycle (beforeunload confirm, goodbye beacon, close hint)"
```

---

### Task 5: 重建 exe + 端到端验收

**Files:**
- 产物: `dist/bpi-vif-manager-web.exe`（构建时自动把 `webui/dist` 复制进 `webapp/static` 并随本任务提交入库）

- [ ] **Step 1: 前端产物入库**

Run（`webui/`）: `pnpm build` → 然后（项目根）`.build-venv\Scripts\python.exe packaging\build_exe.py`
```bash
git add src/bpi_vif_manager/webapp/static
git commit -m "chore: rebuild frontend bundle"
```

- [ ] **Step 2: 构建交付 exe**

Run: `.build-venv\Scripts\python.exe packaging\build_exe.py --out "%USERPROFILE%\Desktop"`（覆盖桌面旧 exe；带低完整性标签时按脚本提示换 `--out` 目录）。

- [ ] **Step 3: 手工验收**（逐条执行并记录结果）

1. 双击 exe → 浏览器打开，桌面上恰好 1 个 `_MEI*`。
2. 再次双击 → 浏览器复开同一 URL（端口不变）；仍只有 1 个 `_MEI`、任务管理器里只有 1 对父子进程。
3. F5 刷新（确认原生弹窗）→ 页面重载后服务仍在（未退出、未触发设备清理）。
4. 关标签页（确认原生弹窗）→ 等 ~10s：`bpi-vif-manager-web` 进程全部消失，桌面 `_MEI*` 自动消失。
5. 任务管理器强杀 exe → 桌面残留 `_MEI*` → 再次双击 exe → 残留 `_MEI*` 被自动清扫，程序正常启动。

- [ ] **Step 4: 全量回归**

Run: `.build-venv\Scripts\python.exe -m pytest tests/ -q` → 无新增失败；`ruff check src/ tests/`、`ruff format --check src/ tests/` 通过。

- [ ] **Step 5: 收尾**

验收中发现的问题回对应任务修复（保持 TDD 循环）；确认所有改动已提交。
