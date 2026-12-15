# 抓包保存路径：浏览选目录 + 工具内默认路径 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** web 版抓包页的「保存路径」提供「浏览…」弹窗选目录（后端列目录 + 前端导航），默认保存路径改为工具文件夹内的相对路径 `captures`。

**Architecture:** 后端新增 `localfs.py` 纯函数模块（工具文件夹定位、保存路径解析、目录列举），`session.capture_start` 与新路由 `GET /api/fs/dirs` 都消费它；前端新增 `DirPickerModal`（antd Modal + 自绘目录行），由 `CaptureTab` 的「浏览…」按钮唤起，选中后回填绝对路径到输入框。

**Tech Stack:** Python 3.12 + FastAPI（后端零新依赖）；React 18 + antd 5 + TypeScript + Vite（前端零新依赖）；pytest / render-smoke（esbuild+node SSR 冒烟）/ screenshot.mjs（CDP 截图）。

**Spec:** `docs/superpowers/specs/2026-12-14-capture-save-path-design.md`

## Global Constraints

- 默认目录名固定 `captures`（相对名）。工具文件夹：冻结（exe）= `Path(sys.executable).parent`（与 `firmware/` 同级）；源码运行 = `Path(__file__).resolve().parents[3]`（项目根）。
- 路径解析规则：空 → `<工具文件夹>/captures`；相对 → `<工具文件夹>/<输入>`；绝对 → 原样；`~` 先展开为用户主目录；输入首尾空白剥除；均 `mkdir(parents=True, exist_ok=True)`。
- `/api/fs/dirs` 只列**子目录名**（不列文件、不给文件内容）；带 `path` 时返回 `{path, parent, dirs}`，`parent` 为文件系统根时必须是 `null`；不带 `path` 返回 `{roots}`（Windows 盘符、POSIX `/`）。
- 桌面 Qt 版（`src/bpi_vif_manager/gui/**`）零改动。
- i18n 新键 en+zh 成对，同时写入 `webui/src/i18n/translations.ts` 与 `src/bpi_vif_manager/webapp/i18n.py`（spec 要求）。en 文案在各任务中给出，须逐字使用（render-smoke 按 en 断言）。
- **测试命令**：仓库根 `python -m pytest tests/ -q`（用系统 Python `C:\Users\tplink\AppData\Local\Programs\Python\Python312\python.exe`；**禁止用 `.build-venv\Scripts\python.exe`**——它带 Low Mandatory Level 标签，写工作区/临时目录会 PermissionError）。基线 **283 passed**。
- **前端命令**（cwd = `webui/`）：
  ```powershell
  $nodeDir = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin"
  $env:PATH = "$nodeDir;" + $env:PATH
  $pnpm = "C:\Users\tplink\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs"
  & "$nodeDir\node.exe" $pnpm build        # 含 tsc --noEmit
  $esbuild = "node_modules\.pnpm\@esbuild+win32-x64@0.21.5\node_modules\@esbuild\win32-x64\esbuild.exe"
  & $esbuild scripts/render-smoke.tsx --bundle --platform=node --format=cjs --jsx=automatic --outfile=scripts/render-smoke.cjs
  & "$nodeDir\node.exe" scripts/render-smoke.cjs
  ```
- 构建后必须同步（仓库根）：`Copy-Item -Recurse -Force webui\dist\* src\bpi_vif_manager\webapp\static\`，`Compare-Object (Get-Content webui\dist\index.html) (Get-Content src\bpi_vif_manager\webapp\static\index.html)` 必须无输出（打包脚本会校验）。
- **不做任何 git 提交**（沿用 2026-12-08 计划惯例；工作区存在用户未提交改动，尤其 `README.md` 只准改指定行）。
- 反目标：浏览接口不得做成通用文件管理器；不引入"浏览器中转写文件"架构。

## Review Focus

1. `~` 开头输入（`~/caps`）必须展开到**用户主目录**，而非工具文件夹下的字面 `~` 目录 → Task 1 `test_resolve_save_dir_expands_home`。
2. 输入带首尾空白/尾随分隔符（`  pcap1/  `）解析结果与规范形一致 → Task 1 `test_resolve_save_dir_strips_whitespace_and_trailing_sep`。
3. `/api/fs/dirs` 传入**文件路径**（非目录）必须报错，不能当空目录返回 → Task 2 `test_fs_dirs_file_path_is_error`。
4. 文件系统根（`C:\` / `/`）的 `parent` 必须为 `null`，否则弹窗「上一级」死循环 → Task 1 `test_list_dirs_root_parent_is_none`。
5. state 快照中 `default_save_dir`（相对名）与 `default_save_dir_resolved`（绝对）必须指向同一目录，否则 UI 提示与实际落盘不一致 → Task 2 `test_state_default_save_dir_pair`。

---

### Task 1: `localfs` 路径与目录模块

**Files:**
- Create: `src/bpi_vif_manager/webapp/localfs.py`
- Test: `tests/test_localfs.py`

**Interfaces:**
- Consumes: 无（纯标准库）。
- Produces（后续任务依赖，签名固定）:
  - `DEFAULT_SAVE_DIR_NAME: str`（值 `"captures"`）
  - `tool_folder() -> Path`
  - `resolve_save_dir(raw: str) -> Path`
  - `list_roots() -> list[str]`
  - `list_dirs(path: str) -> dict[str, Any]`，返回 `{"path": str, "parent": str | None, "dirs": list[str]}`（`dirs` 为**子目录名**、`sorted()` 排序）；目录不存在抛 `FileNotFoundError`、是文件抛 `NotADirectoryError`、不可读让 `PermissionError` 自然传出。

- [ ] **Step 1: 写失败测试**（`tests/test_localfs.py`；monkeypatch `localfs.tool_folder` 返回 `tmp_path`，`test_list_dirs_*` 用真实 `tmp_path`）

```python
from pathlib import Path
from bpi_vif_manager.webapp import localfs

def test_resolve_save_dir_empty_uses_default_under_tool_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("") == tmp_path / "captures"

def test_resolve_save_dir_relative_joins_tool_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("pcap1") == tmp_path / "pcap1"

def test_resolve_save_dir_absolute_untouched(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    target = tmp_path / "abs"
    assert localfs.resolve_save_dir(str(target)) == target

def test_resolve_save_dir_expands_home(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("~/caps") == Path.home() / "caps"

def test_resolve_save_dir_strips_whitespace_and_trailing_sep(monkeypatch, tmp_path):
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    assert localfs.resolve_save_dir("  pcap1/  ") == tmp_path / "pcap1"

def test_list_dirs_returns_sorted_dir_names_only(tmp_path):
    (tmp_path / "b_dir").mkdir()
    (tmp_path / "a_dir").mkdir()
    (tmp_path / "f.txt").write_text("x")
    out = localfs.list_dirs(str(tmp_path))
    assert out["dirs"] == ["a_dir", "b_dir"]
    assert out["path"] == str(tmp_path)
    assert out["parent"] == str(tmp_path.parent)

def test_list_dirs_root_parent_is_none(tmp_path):
    anchor = tmp_path.anchor  # "C:\\" on Windows, "/" on POSIX
    assert localfs.list_dirs(anchor)["parent"] is None

def test_list_dirs_missing_raises(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        localfs.list_dirs(str(tmp_path / "nope"))

def test_list_dirs_file_path_raises(tmp_path):
    import pytest
    f = tmp_path / "f.txt"
    f.write_text("x")
    with pytest.raises(NotADirectoryError):
        localfs.list_dirs(str(f))

def test_list_roots_lists_existing_roots():
    roots = localfs.list_roots()
    assert roots
    assert all(Path(r).is_dir() for r in roots)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest tests/test_localfs.py -q`
Expected: FAIL/ERROR（`ModuleNotFoundError` 或 `AttributeError`——`localfs` 不存在）。

- [ ] **Step 3: 实现 `src/bpi_vif_manager/webapp/localfs.py`**

按 Interfaces 的签名实现。要点：
- `tool_folder()`：`if getattr(sys, "frozen", False): return Path(sys.executable).resolve().parent`，否则 `Path(__file__).resolve().parents[3]`。
- `resolve_save_dir(raw)`：`text = os.path.expanduser((raw or "").strip())`；空则 `p = Path(DEFAULT_SAVE_DIR_NAME)`，否则 `p = Path(text)`；`return p if p.is_absolute() else tool_folder() / p`。
- `list_roots()`：Windows 用 `string.ascii_uppercase` 逐个 `Path(f"{d}:\\").is_dir()` 过滤；POSIX 返回 `["/"]`。
- `list_dirs(path)`：`p = Path(path)`；`p.is_dir()` 为假时区分 `exists()` 抛 `FileNotFoundError` / `NotADirectoryError`；`dirs = sorted(e.name for e in p.iterdir() if e.is_dir())`；`parent = None if p.parent == p else str(p.parent)`；返回 `{"path": str(p), "parent": parent, "dirs": dirs}`。

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest tests/test_localfs.py -q`
Expected: 10 passed。

- [ ] **Step 5: 全量回归**

Run: `python -m pytest tests/ -q`
Expected: 293 passed（283 基线 + 10 新增），无失败。

---

### Task 2: 后端接线（session 默认路径 + `/api/fs/dirs` 路由）

**Files:**
- Modify: `src/bpi_vif_manager/webapp/session.py`（`default_save_dir` 约 :154-156、`state_snapshot` 约 :179、`capture_start` 约 :961-991）
- Modify: `src/bpi_vif_manager/webapp/app.py`（`err()` 约 :125-126 加 `status_code` 参数；新路由加在 Capture 节约 :294-303 旁）
- Test: `tests/test_web_api.py`（沿用 `make_client(monkeypatch)` 夹具）

**Interfaces:**
- Consumes: Task 1 的 `localfs.resolve_save_dir` / `localfs.list_roots` / `localfs.list_dirs` / `localfs.DEFAULT_SAVE_DIR_NAME`。
- Produces:
  - `state_snapshot()` 新增字段 `"default_save_dir_resolved": str(...)`，且 `"default_save_dir"` 恒为 `"captures"`。
  - `GET /api/fs/dirs`（无 query）→ `ok({"roots": [...]})`；`GET /api/fs/dirs?path=...` → `ok({"path", "parent", "dirs"})`；失败 → `err(message, code="fs_dirs", status_code=404)`（envelope `ok: false` 不变，HTTP 状态 404）。
  - `err(message: str, code: str | None = None, status_code: int = 200) -> JSONResponse`（现有调用零改动）。

- [ ] **Step 1: 写失败测试**（追加到 `tests/test_web_api.py`）

```python
def test_state_default_save_dir_pair(monkeypatch, tmp_path):
    from bpi_vif_manager.webapp import localfs
    client = make_client(monkeypatch)
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    snap = client.get("/api/state").json()["data"]
    assert snap["default_save_dir"] == "captures"
    assert snap["default_save_dir_resolved"] == str(tmp_path / "captures")

def test_fs_dirs_roots(monkeypatch):
    client = make_client(monkeypatch)
    body = client.get("/api/fs/dirs").json()
    assert body["ok"] and body["data"]["roots"]
    assert all(isinstance(r, str) for r in body["data"]["roots"])

def test_fs_dirs_lists_subdirs_only(monkeypatch, tmp_path):
    (tmp_path / "b_dir").mkdir()
    (tmp_path / "a_dir").mkdir()
    (tmp_path / "f.txt").write_text("x")
    client = make_client(monkeypatch)
    body = client.get("/api/fs/dirs", params={"path": str(tmp_path)}).json()
    assert body["ok"]
    assert body["data"]["dirs"] == ["a_dir", "b_dir"]
    assert body["data"]["parent"] == str(tmp_path.parent)

def test_fs_dirs_file_path_is_error(monkeypatch, tmp_path):
    f = tmp_path / "f.txt"
    f.write_text("x")
    client = make_client(monkeypatch)
    resp = client.get("/api/fs/dirs", params={"path": str(f)})
    assert resp.status_code == 404
    assert resp.json()["ok"] is False
    assert resp.json()["error"]["message"]

def test_fs_dirs_missing_dir_is_error(monkeypatch, tmp_path):
    client = make_client(monkeypatch)
    resp = client.get("/api/fs/dirs", params={"path": str(tmp_path / "nope")})
    assert resp.status_code == 404
    assert resp.json()["ok"] is False

def test_capture_start_resolves_save_dir(monkeypatch, tmp_path):
    from bpi_vif_manager.webapp import localfs
    client = make_client(monkeypatch)
    s = client.session_under_test
    s.manager = object()  # 满足 connected 检查
    monkeypatch.setattr(localfs, "tool_folder", lambda: tmp_path)
    monkeypatch.setattr(session_mod, "CaptureManager", lambda *a, **k: object())
    spawned = []
    monkeypatch.setattr(
        session_mod.DeviceSession, "_spawn_capture",
        lambda self, mgr, iface, phy, cfg, path: spawned.append(path),
    )
    bands = {"2g": {"channel": 1, "bandwidth": "HT20"}}
    cases = [
        ("", tmp_path / "captures"),
        ("sub/2026", tmp_path / "sub" / "2026"),
        (str(tmp_path / "abs"), tmp_path / "abs"),
    ]
    for raw, expected in cases:
        spawned.clear()
        res = s.capture_start(raw, bands)
        assert res["save_dir"] == str(expected)
        assert expected.is_dir()
        assert spawned and spawned[0].startswith(str(expected))
        s.captures.clear()  # 允许下一轮
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest tests/test_web_api.py -q -k "fs_dirs or default_save_dir or resolves_save_dir"`
Expected: FAIL（`default_save_dir_resolved` KeyError、`/api/fs/dirs` 404、`save_dir` 仍是 `~/bpi-captures` 语义）。

- [ ] **Step 3: 实现**

- `session.py`：`default_save_dir()` 改为 `return localfs.DEFAULT_SAVE_DIR_NAME`（保留 `@staticmethod` 或改普通方法均可，调用点同步）；`state_snapshot` 增加 `"default_save_dir_resolved": str(localfs.resolve_save_dir(""))`；`capture_start` 中 `save_path = Path(save_dir.strip()) if ... else Path(self.default_save_dir())` 与 `save_path.mkdir(...)` 两行替换为 `save_path = localfs.resolve_save_dir(save_dir)` + `save_path.mkdir(parents=True, exist_ok=True)`。
- `app.py`：`err()` 加 `status_code: int = 200` 透传给 `JSONResponse`；新增路由：

```python
@app.get("/api/fs/dirs")
def fs_dirs(path: str | None = None) -> JSONResponse:
    if path is None or not path.strip():
        return ok({"roots": localfs.list_roots()})
    try:
        return ok(localfs.list_dirs(path.strip()))
    except OSError as e:
        return err(str(e) or e.__class__.__name__, code="fs_dirs", status_code=404)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest tests/test_web_api.py -q`
Expected: 全部 passed（原 16 + 新 6）。

- [ ] **Step 5: 全量回归**

Run: `python -m pytest tests/ -q`
Expected: 299 passed（293 + 6 新增），无失败。

---

### Task 3: 前端 API + i18n + `DirPickerModal`

**Files:**
- Modify: `webui/src/api.ts`（`AppState` 约 :75-89 加字段；文件末尾加两个 API 函数与类型）
- Modify: `webui/src/i18n/translations.ts`（新键 + 改 `cap_save_path_placeholder`）
- Modify: `src/bpi_vif_manager/webapp/i18n.py`（同名键照抄，spec 要求双写）
- Create: `webui/src/components/DirPickerModal.tsx`
- Test: `webui/scripts/render-smoke.tsx`（加 3 个用例）

**Interfaces:**
- Consumes: Task 2 的 `GET /api/fs/dirs` 契约。
- Produces（Task 4 依赖）:
  - `export interface DirListing { path: string; parent: string | null; dirs: string[] }`
  - `export function apiGetDirRoots(): Promise<{ roots: string[] }>`
  - `export function apiListDir(path: string): Promise<DirListing>`
  - `AppState` 增加 `default_save_dir_resolved?: string;`（`default_save_dir` 注释改为"相对名"）。
  - `export default function DirPickerModal(props: { open: boolean; onSelect: (path: string) => void; onCancel: () => void }): JSX.Element`
  - `export function DirPickerBody(props: DirPickerBodyProps): JSX.Element`，其中

```ts
interface DirPickerBodyProps {
  path: string | null;   // null = roots 视图（此电脑）
  roots: string[];
  dirs: string[];
  loading: boolean;
  error: string | null;
  onEnter: (path: string) => void;
  onUp: () => void;
  onSelect: () => void;
  onCancel: () => void;
}
```

行为契约：roots 视图列出 `roots` 行（点击 `onEnter(root)`）；目录视图列出 `dirs` 行（点击 `onEnter(join(path, name))`，分隔符跟随 `path`）；`onUp` 仅在 `path === null`（roots 视图）时禁用——目录视图中 `parent === null`（文件系统根）点「上一级」**返回此电脑视图**（`DirPickerModal` 用 `load(view.parent)`，null 即 roots），避免 `C:\` 处死角；`onSelect` 在 `path === null` 时禁用；`loading`/`error`/空目录分别显示对应文案。`DirPickerModal` 持有状态与取数（`open` 变 true 时先取 roots，进入目录取 `apiListDir`），`onSelect(listing.path)` 上抛绝对路径。

i18n 新键（en 值逐字使用，zh 如下）：

| key | en | zh |
|---|---|---|
| `cap_browse` | `Browse…` | `浏览…` |
| `cap_browse_title` | `Select Save Folder` | `选择保存目录` |
| `cap_browse_up` | `Up` | `上一级` |
| `cap_browse_select` | `Select This Folder` | `选择此文件夹` |
| `cap_browse_cancel` | `Cancel` | `取消` |
| `cap_browse_empty` | `No subfolders here` | `此目录下没有子目录` |
| `cap_browse_loading` | `Loading…` | `加载中…` |
| `cap_browse_load_failed` | `Failed to list: {error}` | `读取目录失败: {error}` |
| `cap_browse_roots` | `This PC` | `此电脑` |
| `resolved_save_dir` | `Saves to: {dir}` | `实际保存到：{dir}` |

`cap_save_path_placeholder` 改为 en `Absolute path on this PC, or a path relative to the tool folder; leave empty to use {default_dir}` / zh `本机上的绝对路径或相对工具文件夹的路径；留空则使用 {default_dir}`（`{default_dir}` 参数名不变）。

- [ ] **Step 1: 写失败测试**（`webui/scripts/render-smoke.tsx` 的 `cases` 对象加 3 项，且在 `for` 循环断言区加对应分支）

```tsx
DirPickerRoots: wrap(
  <DirPickerBody path={null} roots={['C:\\', 'D:\\']} dirs={[]}
    loading={false} error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
),
DirPickerDir: wrap(
  <DirPickerBody path={'C:\\Tool'} roots={[]} dirs={['captures', 'firmware']}
    loading={false} error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
),
DirPickerStates: wrap(
  <>
    <DirPickerBody path={'C:\\a'} roots={[]} dirs={[]}
      loading={false} error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
    <DirPickerBody path={'C:\\b'} roots={[]} dirs={[]}
      loading error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
    <DirPickerBody path={'C:\\c'} roots={[]} dirs={[]}
      loading={false} error={'boom'} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
  </>
),
```

断言分支（注意：antd5 原生 button 禁用**不**渲染 `ant-btn-disabled` 类，用 `disabled` 属性标记）：

```tsx
if (name === 'DirPickerRoots') {
  for (const needle of ['This PC', 'C:\\', 'D:\\', 'Select This Folder', 'Cancel', 'Up']) {
    if (!html.includes(needle)) throw new Error(`dir picker roots missing: ${needle}`);
  }
  if (!html.includes('disabled=""')) throw new Error('select must be disabled at roots view');
}
if (name === 'DirPickerDir') {
  for (const needle of ['C:\\Tool', 'captures', 'firmware', 'Select This Folder']) {
    if (!html.includes(needle)) throw new Error(`dir picker dir view missing: ${needle}`);
  }
  if (html.includes('disabled=""')) throw new Error('nothing should be disabled in dir view');
}
if (name === 'DirPickerStates') {
  for (const needle of ['No subfolders here', 'Loading…', 'Failed to list: boom']) {
    if (!html.includes(needle)) throw new Error(`dir picker state missing: ${needle}`);
  }
}
```

- [ ] **Step 2: 打包跑冒烟确认失败**

按 Global Constraints 的 esbuild + node 命令。
Expected: esbuild 报 `Could not resolve "./components/DirPickerModal"`，exit ≠ 0——失败原因正是缺组件，继续。

- [ ] **Step 3: 实现 api.ts / translations.ts / webapp i18n / DirPickerModal**

`api.ts` 新增（用现有 `request()`）：

```ts
export interface DirListing { path: string; parent: string | null; dirs: string[] }
export function apiGetDirRoots(): Promise<{ roots: string[] }> { return request('/api/fs/dirs'); }
export function apiListDir(path: string): Promise<DirListing> {
  return request(`/api/fs/dirs?path=${encodeURIComponent(path)}`);
}
```

`DirPickerModal.tsx`：`DirPickerBody` 为纯展示组件（Modal 内容 = 当前路径行〔等宽〕+ Up 按钮 + 目录行列表 + 底部 Select/Cancel），`DirPickerModal` 用 antd `Modal open={open} title={t('cap_browse_title')} footer={null}` 自绘 footer；取数失败置 `error`，`dirs` 为空时显示 `cap_browse_empty`。标题/按钮全部走 `t()`。

- [ ] **Step 4: 打包跑冒烟确认通过**

按 Global Constraints 命令。
Expected: `All render smoke tests passed.`、16 用例全 OK、exit 0。

---

### Task 4: `CaptureTab` 集成（浏览按钮 + 提示行 + placeholder）

**Files:**
- Modify: `webui/src/components/CaptureTab.tsx`（约 :189、:237-251）
- Modify: `webui/scripts/render-smoke.tsx`（`CaptureTab` 用例加断言）
- Modify: `webui/scripts/fixtures.mjs`（`stateFor` 约 :103 改 `default_save_dir` 对）

**Interfaces:**
- Consumes: Task 3 的 `DirPickerModal`（default export）。
- Produces: `CaptureTab` 保存路径行 = 标签 + `Input` + 「浏览…」Button（`disabled={capturing}`，与 Input 一致）+ `DirPickerModal`（`onSelect` 回填 `setSaveDir(path)` 并关闭）；提示行同时渲染 `t('default_save_dir', { dir })` 与 `t('resolved_save_dir', { dir })`。

- [ ] **Step 1: 写失败测试**（`render-smoke.tsx` 的 `CaptureTab` 分支加断言）

```tsx
if (name === 'CaptureTab') {
  // …既有断言保留…
  if (!html.includes('Browse')) throw new Error('capture tab must offer the browse button');
  if (!html.includes('relative to the tool folder')) throw new Error('placeholder copy must explain relative paths');
}
```

- [ ] **Step 2: 打包跑冒烟确认失败**

Expected: `FAIL CaptureTab: capture tab must offer the browse button`，其余用例 OK，exit 1。

- [ ] **Step 3: 实现 `CaptureTab.tsx` 与 fixtures**

- `const [browseOpen, setBrowseOpen] = useState(false);`
- `defaultSaveDir` 回退值 `'bpi-captures'` 改 `'captures'`（约 :189）。
- Input 行（约 :237-251）：Input 后加 `<Button disabled={capturing} onClick={() => setBrowseOpen(true)}>{t('cap_browse')}</Button>`；`<DirPickerModal open={browseOpen} onSelect={(p) => { setSaveDir(p); setBrowseOpen(false); }} onCancel={() => setBrowseOpen(false)} />`；提示区在现有 `default_save_dir` 文案后追加 `{appState?.default_save_dir_resolved ? <Text type="secondary">{t('resolved_save_dir', { dir: appState.default_save_dir_resolved })}</Text> : null}`。
- `fixtures.mjs` `stateFor`：`default_save_dir: 'C:\\Captures'` 改为 `default_save_dir: 'captures', default_save_dir_resolved: 'C:\\Tool\\bpi-vif-manager\\captures'`。

- [ ] **Step 4: 打包跑冒烟确认通过**

Expected: 16 用例全 OK、exit 0（含 CaptureTab 新断言）。

---

### Task 5: 构建同步 + 截图 + README + 全量验收

**Files:**
- Modify: `webui/scripts/fixtures.mjs`（routes 加 `/api/fs/dirs` 夹具）
- Modify: `webui/scripts/screenshot.mjs`（`SHOTS` 加 1 张 + `shot.browse` 点击块）
- Modify: `README.md`（**仅**第 41 行那条 bullet；该文件有用户未提交改动，禁止动其它行）

**Interfaces:**
- Consumes: Task 3/4 的组件与文案（截图断言 `.ant-modal` 出现与目录行文本）。
- Produces: 16 张截图矩阵含 `16-browse-modal.png`；`webapp/static` 与 `webui/dist` 同步一致；README 与新行为一致。

- [ ] **Step 1: 截图夹具与 shot**

- `fixtures.mjs` routes 加：`{ method: 'GET', match: '/api/fs/dirs', body: ok({ roots: ['C:\\', 'D:\\'] }) }`（放 `/api/state` 条目旁）。
- `screenshot.mjs`：`SHOTS` 加 `{ name: '16-browse-modal', variant: 'data', tab: 'capture', width: 1440, height: 900, browse: true, expect: '.ant-modal' }`；在 `shot.scan` 块旁加同款 `shot.browse` 块：`(() => { const b = [...document.querySelectorAll('button')].find((x) => x.textContent.includes('Browse')); if (b) b.click(); return !!b; })()`，失败信息 `browse button`。

- [ ] **Step 2: 构建 + 同步 + 冒烟**

按 Global Constraints：`pnpm build` → esbuild+render-smoke（16/16 OK）→ 仓库根同步 `webui\dist\*` → `webapp\static\` → `Compare-Object` 两 index.html 无输出。
Expected: 全绿、Compare-Object 无输出。

- [ ] **Step 3: Python 全量回归**

Run: `python -m pytest tests/ -q`
Expected: 299 passed（基线 283 + Task 1 十 + Task 2 六），无失败。

- [ ] **Step 4: 截图验证**

先起服务（后台 job）：`python -m bpi_vif_manager.webapp.launcher`（默认 `127.0.0.1:8765`）；cwd `webui/` 跑 `& "$nodeDir\node.exe" scripts\screenshot.mjs 16-browse-modal`。
Expected: `OK 16-browse-modal`、exit 0。用 `read` 看 `webui/shots/16-browse-modal.png`：抓包页保存路径行有「Browse…」按钮，弹窗标题 `Select Save Folder`、显示 `This PC` 与 `C:\`、`D:\` 两行、底部 `Select This Folder`（禁用）与 `Cancel`。完毕杀掉服务 job。

- [ ] **Step 5: README 更新**

第 41 行 bullet 改为：
`- 抓包保存路径支持文本输入与「浏览…」弹窗选目录（运行 exe 的 PC 上的路径），留空默认 <工具目录>/captures 并自动创建；输入相对路径时以工具文件夹为基准解析`
（不碰 README 其它任何行；`git diff README.md` 只应看到该行与用户既有改动。）

- [ ] **Step 6: 终检**

`git status --short`：改动只落 `src/bpi_vif_manager/webapp/**`、`webui/**`、`src/bpi_vif_manager/webapp/static/**`、`tests/**`、`README.md`、`docs/superpowers/**`；**无任何 git 提交**。向使用者呈现 `16-browse-modal.png` 与设计文档目检。
