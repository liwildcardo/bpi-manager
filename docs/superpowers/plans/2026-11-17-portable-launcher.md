# 便携双击启动脚本 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 项目根目录产出 `启动.bat` + `runtime/`（嵌入式 Python 预装依赖），随代码发给零环境的 Windows 电脑，双击即启动服务并打开浏览器。

**Architecture:** 生成器（开发机一条命令）下载 python.org 嵌入式 Python、改写其 `python312._pth`（写入 `Lib\site-packages` 与 `..\..\src`，绕过 _pth 对 PYTHONPATH 的屏蔽）、从阿里云 PyPI 镜像下载运行时 wheel 并解压进 site-packages（无 pip 运行时）、自检导入；`启动.bat` 检查 runtime 后直接 `runtime\python\python.exe -m bpi_vif_manager.webapp.launcher %*`（参数透传，便于 `--no-browser` 冒烟）。

**Tech Stack:** Python 3.12 标准库（urllib/zipfile/subprocess）、批处理、现有 launcher。

**Spec:** `docs/superpowers/specs/2026-11-17-portable-launcher-design.md`

## Global Constraints

- 运行时依赖仅三个：`fastapi`、`uvicorn[standard]`、`python-multipart`（版本取 `.build-venv` 实测可用值，写入 `requirements-runtime.txt`）；httpx 属 dev，不进 runtime
- 嵌入式 Python：`python-3.12.10-embed-amd64.zip`，主源 `https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip`，备源 `https://registry.npmmirror.com/-/binary/python/3.12.10/python-3.12.10-embed-amd64.zip`
- wheel 下载固定 `-i https://mirrors.aliyun.com/pypi/simple --only-binary=:all: --platform win_amd64 --python-version 3.12`（本机 PyPI 直连不可达；win 平台限定防拉错轮子）
- `_pth` 必须含 `Lib\site-packages` 与 `..\..\src`（相对 `runtime/python/`，到仓库 `src/`）；不删 `_pth`（保留嵌入式快速启动语义）
- 依赖在**生成期**解压进 site-packages；运行期不出现 pip/get-pip/任何网络请求
- `启动.bat`：UTF-8 **无 BOM** + 首段 `chcp 65001`；`cd /d "%~dp0"`；缺 `runtime\python\python.exe` 时中文报错 + `pause` 不闪退；末尾 `pause`
- 前端静态已在 `src/bpi_vif_manager/webapp/static`，不需要 node/pnpm
- exe 分发 zip **无需改动**：`stage_package` 只拷 exe+使用说明+firmware 三件套，本就不含源码与 runtime（既有 `test_stage_package_layout` 已钉住该结构）
- 本仓库非 git 工作区：任务收尾检查点 = 全量 pytest + ruff，而非 commit

## Review Focus

1. **wheel 拉错平台/多出无关轮子**（uvloop 无 win 版、--platform 缺失会解析失败）→ Task 1 `test_build_pip_download_cmd_pins_mirror_and_platform`（断言含 aliyun index、`--only-binary=:all:`、`--platform win_amd64`）
2. **`_pth` 改写不幂等或漏行**（生成器重复跑产生重复行/丢掉 src 路径 → 收件人 ImportError）→ Task 1 `test_fix_pth_idempotent_and_contains_paths`（两次执行结果一致且含两关键行）
3. **wheel 解压不完整或位置错**（进错目录 → import fastapi 失败）→ Task 1 `test_install_wheels_extracts_into_site_packages`（伪造迷你 wheel → 断言包文件落点 + 返回数）
4. **收件人只拷了 bat 或目录残缺** → Task 2 `test_launch_bat_checks_runtime_and_pauses`（bat 内容断言：存在性检查、中文错误、pause、`%*` 透传、launcher 调用）
5. **双击后实际起不来**（_pth/依赖/静态任一问题）→ Task 3 干净副本实测：仅拷 `启动.bat`+`runtime/`+`src/` 到临时目录，`cmd /c 启动.bat --no-browser --port 8861` → `/api/state` 200 → shutdown 干净退出

---

### Task 1: 依赖清单与生成器（TDD）

**Files:**
- Create: `requirements-runtime.txt`
- Create: `packaging/build_portable_runtime.py`
- Test: `tests/test_portable_launcher.py`

**Interfaces:**
- Consumes: 无（标准库；`pip download` 经 subprocess 调 `.build-venv` 的 pip）
- Produces（后续任务与自检依赖）:
  - `requirements-runtime.txt`：三行 pin（`fastapi==X`、`uvicorn[standard]==Y`、`python-multipart==Z`，值取 `.build-venv\Lib\site-packages` 已装版本）
  - `embeddable_candidates() -> list[str]`（主源+备源 URL，版本常量 `PYTHON_VERSION = "3.12.10"`）
  - `build_pip_download_cmd(req_file: Path, dest: Path) -> list[str]`（含 aliyun index、`--only-binary=:all:`、`--platform win_amd64`、`--python-version 3.12`）
  - `fix_pth(python_dir: Path) -> None`（glob `python*._pth`，确保两关键行、幂等）
  - `install_wheels(wheels_dir: Path, site_packages: Path) -> int`（逐 wheel zipfile 解压，返回文件数）
  - `main(argv) -> int`（下载→解压→改 _pth→装 wheel→冒烟自检→打印体积）

- [x] **Step 1: 写失败测试** `tests/test_portable_launcher.py`：
  `test_requirements_covers_exactly_runtime_deps`（文件恰含 fastapi/uvicorn/python-multipart 三行、无 httpx/pyside6）、
  `test_embeddable_candidates_have_primary_and_mirror`（两条 URL、均含 `3.12.10-embed-amd64.zip`）、
  `test_build_pip_download_cmd_pins_mirror_and_platform`（见 Review Focus 1）、
  `test_fix_pth_idempotent_and_contains_paths`（tmp 造 `python312._pth` 默认内容 → 执行后含 `Lib\site-packages`、`..\..\src`，再执行一遍结果不变）、
  `test_install_wheels_extracts_into_site_packages`（tmp 造 `foo-1.0-py3-none-any.whl`（zip，内含 `foo/__init__.py`）→ 执行后 `site_packages/foo/__init__.py` 存在且返回值 ≥1）
- [x] **Step 2: 运行确认失败** `pytest tests/test_portable_launcher.py -q` → ModuleNotFoundError
- [x] **Step 3: 实现** `requirements-runtime.txt`（先用 `pip show`/`pip list` 取 `.build-venv` 实测版本填 pin）与 `packaging/build_portable_runtime.py` 按 Interfaces；`main` 流程：下载嵌入式（主源失败换备源）→ 解压到 `runtime/python/` → `fix_pth` → `pip download`（subprocess，失败退出非零）→ `install_wheels` 进 `runtime/python/Lib/site-packages/` → 冒烟：`subprocess.run([runtime_python, "-c", "import fastapi, uvicorn, multipart; import bpi_vif_manager.webapp.app"], cwd=仓库根)` 非零即失败退出
- [x] **Step 4: 运行确认通过** `pytest tests/test_portable_launcher.py -q` → PASS
- [x] **Step 5: 检查点** `pytest tests -q` 全绿 + `ruff check packaging/build_portable_runtime.py tests/test_portable_launcher.py` 无告警

### Task 2: 启动脚本与文档

**Files:**
- Create: `启动.bat`
- Modify: `README.md`（新增「双击启动（免环境）」小节，置于 Web 版使用之后；FAQ 补两条：关窗口=停服务、目录须整体拷贝）
- Test: `tests/test_portable_launcher.py`（追加）

**Interfaces:**
- Consumes: Task 1 的 `runtime/python/python.exe` 布局（路径写死为 `runtime\python\python.exe`）
- Produces: `启动.bat`（双击入口；`%*` 参数透传给 launcher）

- [x] **Step 1: 写失败测试** `test_launch_bat_checks_runtime_and_pauses`：读 `启动.bat`（utf-8）断言含 `chcp 65001`、`cd /d "%~dp0"`、`runtime\python\python.exe`、`-m bpi_vif_manager.webapp.launcher`、`%*`、`pause`、缺 runtime 的中文错误提示片段（如 `缺少 runtime`）
- [x] **Step 2: 运行确认失败**（文件不存在 → FAIL）
- [x] **Step 3: 实现 `启动.bat`**（UTF-8 无 BOM；结构见 Spec：chcp → cd → 存在性检查(缺失: 中文提示+pause+exit /b 1) → 执行 launcher → 末尾 pause）
- [x] **Step 4: README 小节**：双击 `启动.bat` 的效果、前提（Windows10/11 x64、整目录拷贝）、`runtime` 刷新命令（`python packaging/build_portable_runtime.py`）
- [x] **Step 5: 运行确认通过** + 检查点：`pytest tests -q` 全绿 + ruff 无告警

### Task 3: 真实生成 runtime + 干净副本冒烟验收

**Files:** 产物 `runtime/`（生成器产出，约 25-60MB）；`docs/superpowers/plans/...` checkbox 勾选

- [x] **Step 1: 运行生成器** `.build-venv\Scripts\python.exe packaging\build_portable_runtime.py`（需网络：python.org 或 npmmirror + 阿里云 PyPI；自带冒烟自检须通过）
- [x] **Step 2: 核验产物** `runtime/python/python.exe` 存在、`python*._pth` 含两关键行、`Lib/site-packages` 含 fastapi/uvicorn/multipart、体积打印合理
- [x] **Step 3: 干净副本冒烟（Review Focus 5）**：仅复制 `启动.bat`、`runtime/`、`src/` 到 `%TEMP%\portable-smoke\`（无 .build-venv、无 webui）→ 后台 `cmd /c 启动.bat --no-browser --port 8861` → 轮询 `/api/state` 200、`/` 含 BPi VIF Manager → `POST /api/shutdown` → 进程退出码 0 → 清理临时目录
- [x] **Step 4: 回归**：全量 `pytest tests -q` 全绿 + `ruff check src/ tests/ packaging/` 无告警
- [x] **Step 5: 交付**：回报 runtime 体积、冒烟证据、双击方式说明（附设计文档中"build_dist_package 需排除 runtime"一条为误记——stage 只拷三件套，已核对无需改动）
