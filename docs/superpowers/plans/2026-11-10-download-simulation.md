# 业务仿真（大文件下载） Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在虚拟有线客户端页新增「业务仿真」卡片，对选中的虚拟有线客户端并行执行限速大文件下载（文件体丢弃），逐客户端标记成功/失败并统计流量。

**Architecture:** 纯函数协议层构造设备侧 shell 命令并解析 `/proc/net/dev` 与状态文件；`SimulationSession` 以单 SSH 调度会话拉起全部 curl（后台化、退出码写 /tmp 状态文件），2s 轮询产出逐客户端进度并经 SSE 推送；REST 启停；前端在 WiredTab 挂 SimPanel 卡片。

**Tech Stack:** Python 3.10+（FastAPI/uvicorn 现有栈、ssh_utils 复用）、React18 + AntD5 + Vite、pytest、PyInstaller。

**Spec:** `docs/superpowers/specs/2026-11-10-download-simulation-design.md`

## Global Constraints

- 不改动现有核心模块行为：`wireless_manager/wired_manager/ssh_utils/lan_ip/capture` 只读复用；虚拟有线接口命名固定为 `wcl{N}`（网络接口 `wcl{N}_net`）
- 每客户端限速默认 1 Mbps → `--limit-rate 128K`；文件体丢 `-o /dev/null`；成功 = 退出码 0
- 并发上限 200（常量 `MAX_CONCURRENT = 200`），超出排队，排队数进日志
- 默认 URL 固定为 `https://mirrors.huaweicloud.com/alpine/v3.20/releases/x86_64/netboot-3.20.10/initramfs-lts`
- 下载命令固定带 `-k`（容忍无 CA 的 https）、`-L`（跟随重定向，预置官方直链为 302）与浏览器 UA；URL/路径经 `shlex.quote` 防注入
- 业务类型字段 `type`，当前唯一合法值 `"download"`，其他值报错（为后续业务留分发口）
- i18n en/zh 双语全量；日志 key 放 `webapp/i18n.py`（复制表），UI key 放 `webui/src/i18n`
- 本仓库非 git 工作区：任务收尾检查点 = 全量测试 + ruff，而非 commit
- 前端构建：`PATH` 注入 node 目录后 `pnpm build`（base:'./'）；exe 交付经 `packaging/build_exe.py --skip-integrate --out <项目外目录>`（规避低完整性标签）

## Review Focus

1. **URL/路径 shell 注入**：手动输入 URL 含引号/分号/反引号时必须作为字面参数传给 curl → Task 1 `test_start_command_quotes_url_and_paths`
2. **选中目标里有无 IP（离线）客户端**：跳过并计入 `skipped`，不得把整批标失败 → Task 2 `test_start_skips_targets_without_ip`
3. **停止后的语义**：排队中+下载中的客户端一律标 `stopped`（非 failed），且设备上无残留下载进程（PID 文件全杀）→ Task 2 `test_stop_marks_stopped_and_kills_pids`
4. **设备缺 curl**：启动前置探测，缺失时报明确错误（`sim_tool_missing`），不得静默无响应 → Task 2 `test_missing_tool_reports_error`
5. **重复启动**：仿真运行中再次启动必须拒绝（错误信封），不得叠加两批进程 → Task 3 `test_start_while_running_rejected`
6. **状态文件残留**：上一轮的退出码不得被误读进新一轮 → Task 1 `test_start_command_truncates_state_files`（启动命令先清空状态/ PID 文件）

---

### Task 1: 下载仿真协议层（纯函数）

**Files:**
- Create: `src/bpi_vif_manager/simulation.py`
- Test: `tests/test_simulation.py`

**Interfaces:**
- Consumes: 无（纯函数，仅标准库 `shlex`/`re`/`dataclasses`）
- Produces（后续任务按此签名调用）:
  - `@dataclass DownloadTarget: index: int; iface: str; ip: str`
  - `rate_limit_arg(mbps: float) -> str`（1.0 → `"128K"`；0.5 → `"64K"`；四舍五入到 1K）
  - `build_start_command(targets: list[DownloadTarget], url: str, rate_arg: str, status_path: str, pid_path: str) -> str`
    —— 单条 POSIX shell 命令：先清空 status_path/pid_path，再对每个 target 后台启动
    `curl -k -A <固定浏览器UA> --interface <ip> --limit-rate <rate_arg> -o /dev/null <url>`，
    退出码追加写 `"<index>:<code>"` 到 status_path，PID 追加写 pid_path
  - `build_stop_command(pid_path: str) -> str`（`kill $(cat pid_path)` 语义，容忍空文件/进程已退出）
  - `build_poll_command(status_path: str, ifaces: list[str]) -> str`（输出过滤后的 `/proc/net/dev` 行 + 状态文件内容）
  - `parse_rx_bytes(proc_net_dev_text: str) -> dict[str, int]`（接口名 → 累计接收字节）
  - `parse_statuses(status_text: str) -> dict[int, int]`（index → 退出码）

- [x] **Step 1: 写失败测试** `tests/test_simulation.py`：
  `test_rate_limit_arg_converts_mbps`（1.0→"128K"、0.5→"64K"、2→"256K"）、
  `test_start_command_quotes_url_and_paths`（url 含 `'; rm -rf /; '` 时输出中该串只经 shlex.quote 出现，且不出现未引号的分号）、
  `test_start_command_truncates_state_files`（输出含对 status_path/pid_path 的清空动作）、
  `test_start_command_binds_interface_and_rate`（含 `--interface 192.168.10.2`、`--limit-rate 128K`、`-o /dev/null`、每目标 PID 记录）、
  `test_parse_rx_bytes_reads_proc_net_dev`（含 `wcl3: 1234 0 ...` 格式行与非 wcl 行）、
  `test_parse_statuses_reads_codes`（`"3:0\n4:22\n"` → `{3:0, 4:22}`）、
  `test_build_stop_and_poll_commands`（stop 公式含 pid_path；poll 输出包含 status_path 与 ifaces 名）
- [x] **Step 2: 运行确认失败** `pytest tests/test_simulation.py -v` → 全部 FAIL（模块不存在）
- [x] **Step 3: 实现 `src/bpi_vif_manager/simulation.py`** 按上面 Interfaces 的签名；start 命令用 `nohup sh -c 'curl ...; echo "$idx:$?" >> status' &` 逐目标拼接（细节由实现者定，测试为准）
- [x] **Step 4: 运行确认通过** `pytest tests/test_simulation.py -v` → PASS
- [x] **Step 5: 检查点** `pytest tests -q` 全绿 + `ruff check src/bpi_vif_manager/simulation.py tests/test_simulation.py` 无告警

### Task 2: SimulationSession 执行器

**Files:**
- Create: `src/bpi_vif_manager/webapp/simulation.py`
- Test: `tests/test_web_simulation.py`

**Interfaces:**
- Consumes: Task 1 全部签名；`bpi_vif_manager.ssh_utils.ssh_exec`（可被 monkeypatch 的模块级导入：`from bpi_vif_manager.ssh_utils import ssh_exec`，测试替换 `bpi_vif_manager.webapp.simulation.ssh_exec`）；`WiredManager.get_client_statuses() -> list[WiredClientStatus]`（取 index/macaddr/ip_address）
- Produces:
  - `class SimulationSession:`
    - `__init__(self, host: str, username: str, events: EventBus)`
    - `start(self, targets: list[DownloadTarget], url: str, rate_mbps: float) -> dict`（返回 `{"started": int, "queued": int, "skipped": int}`；运行中重复调用抛 `SimulationBusyError`；缺工具抛 `SimulationToolError`）
    - `stop(self) -> dict`（`{"stopped": int}`）
    - `rows(self) -> list[dict]`（`{"index", "iface", "ip", "state", "bytes", "speed_bps"}`，state ∈ queued|running|success|failed|stopped）
    - `running: bool` 属性
    - 轮询线程周期 2s：一条 `build_poll_command` 读回 rx_bytes+退出码 → 更新行状态/流量/瞬时速度（速度=字节增量/间隔）→ `events.publish({"type":"sim-progress","running":..., "rows": [...]})`；空位（<MAX_CONCURRENT）时为排队目标发 `build_start_command` 补位
    - 全部行到终态（success/failed/stopped）→ publish 一次并停线程
  - `class SimulationBusyError(Exception)` / `class SimulationToolError(Exception)`

- [x] **Step 1: 写失败测试** `tests/test_web_simulation.py`（用假 `ssh_exec`，monkeypatch 模块属性；假 EventBus 收集事件）：
  `test_start_skips_targets_without_ip`（2 目标其一 ip="" → started==1 且 skipped==1）、
  `test_missing_tool_reports_error`（探测命令返回 code!=0 → 抛 SimulationToolError）、
  `test_poll_marks_success_and_failed`（状态文件 `1:0`、`2:22` → 行 1 success、2 failed，且 sim-progress 事件行一致）、
  `test_stop_marks_stopped_and_kills_pids`（running 中调用 stop → 行全部 stopped、stop 命令被执行过、事件 running=False）、
  `test_queue_overflow_starts_in_chunks`（构造 205 目标 → 首次启动命令恰含 200 个 curl，轮询补位启动余 5 个）、
  `test_speed_computed_from_byte_delta`（两次轮询 rx_bytes 1000→3000，间隔 2s → speed_bps=1000）
- [x] **Step 2: 运行确认失败** → 全部 FAIL（模块不存在）
- [x] **Step 3: 实现 `webapp/simulation.py`**：状态机与轮询按 Interfaces；curl 探测命令为 `command -v curl`（缺失即 SimulationToolError，不回退 wget——设计文档的兜底 APK 安装交给用户手动，保持运行时确定性）
- [x] **Step 4: 运行确认通过** `pytest tests/test_web_simulation.py -v` → PASS
- [x] **Step 5: 检查点** 全量测试 + ruff 无告警

### Task 3: REST 路由 + SSE + 后端 i18n

**Files:**
- Modify: `src/bpi_vif_manager/webapp/app.py`（新增三个路由）、`src/bpi_vif_manager/webapp/session.py`（持有 `SimulationSession` 并提供目标解析）
- Modify: `src/bpi_vif_manager/webapp/i18n.py`（新增日志 key）
- Test: `tests/test_web_api.py`（追加用例）

**Interfaces:**
- Consumes: Task 2 的 `SimulationSession`/异常类型；既有 `DeviceSession`、`EventBus`、envelope 工具
- Produces（前端契约，冻结）:
  - `POST /api/simulation/start` body `{"type":"download","url":str,"rate_limit_mbps":float,"indices":[int]|"all"}` → `{"started","queued","skipped"}`；运行中重复调用 → `{"ok":false,"error":{"message":<译文>,"code":"sim_busy"}}`
  - `POST /api/simulation/stop` → `{"stopped": int}`
  - `GET /api/simulation/status` → `{"running": bool, "rows": [...]}`
  - SSE 新事件 `{"type":"sim-progress","running": bool, "rows": [...]}`
  - 日志 key：`sim_started`（count/url）、`sim_queued`（count/cap）、`sim_stopped`、`sim_finished`（ok/fail）、`sim_tool_missing`、`sim_busy`（en/zh 各一条，文案自拟但含义与 key 一致）
  - 目标解析规则：`indices:"all"` = 当前全部有线客户端；否则按给定 index；**ip 为空的目标跳过并计入 skipped**；`type`≠"download" → `code:"sim_unknown_type"`

- [x] **Step 1: 写失败测试**：`test_start_while_running_rejected`（连点两次，第二次 `code=="sim_busy"`）、`test_start_all_resolves_targets`（"all" 覆盖全部在线客户端并跳过无 IP 者）、`test_simulation_status_endpoint`（rows 形状与 state 枚举）、`test_unknown_type_rejected`（`type:"video"` → `sim_unknown_type`）、`test_sim_events_reach_sse_history`（启动后 EventBus history 含 sim-progress/log）
- [x] **Step 2: 运行确认失败**
- [x] **Step 3: 实现路由与持有逻辑**（SimulationSession 挂在 DeviceSession 上，connect 后可用 host/username 初始化；断开时 stop 并复位）
- [x] **Step 4: 运行确认通过**
- [x] **Step 5: 检查点** 全量测试 + ruff 无告警

### Task 4: 前端 SimPanel + 接线 + i18n

**Files:**
- Create: `webui/src/components/SimPanel.tsx`
- Modify: `webui/src/api.ts`（3 个端点 + `SimRow` 类型 + `startSimulation/stopSimulation/getSimulationStatus`）、`webui/src/events.ts`（`sim-progress` 事件）、`webui/src/components/WiredTab.tsx`（挂卡片，传 `selected: number[]`）、`webui/src/i18n/translations.ts`（key 与 Task 3 的日志 key 同名 + UI 文案 key：`sim_title/sim_type/sim_type_download/sim_url/sim_rate_limit/sim_start_selected/sim_start_all/sim_stop/sim_status_queued/sim_status_running/sim_status_success/sim_status_failed/sim_status_stopped/sim_col_traffic/sim_col_speed`，en/zh）

**Interfaces:**
- Consumes: Task 3 契约；`WiredTab` 已有的勾选状态（`selected: number[]`）
- Produces: `<SimPanel selected={number[]} allIndices={number[]} />`（"按选中执行" 用 selected，"全部执行" 用 allIndices，均由 WiredTab 传入）

- [x] **Step 1: 实现组件**：卡片含 业务类型 Select（仅"大文件下载"）、URL Input（预填 Task 3 默认 URL 常量）、限速 InputNumber（默认 1，min 0.1，step 0.5）、"按选中执行/全部执行/停止" 按钮（运行中禁用前两者、启用停止）、进度表（MAC/IP/状态 Tag 三色/已下载流量 `_format_size` 同款/瞬时速度 KB/s 或 MB/s）。SSE `sim-progress` 即时刷新；`sim_busy` 错误 toast
- [x] **Step 2: i18n 全量补齐**（`tsc --noEmit` 无缺失引用）
- [x] **Step 3: 构建验证**：`PATH` 注入 node → `pnpm build` 零错误（含 tsc）
- [x] **Step 4: 检查点**：`pnpm build` 产物在 `webui/dist`（base:'./'）

### Task 5: 集成 + exe 重建 + 端到端验收

**Files:**
- Modify: `README.md`（业务仿真模块使用说明一段）
- 产物: `dist/bpi-vif-manager-web.exe` + 桌面副本

**Interfaces:**
- Consumes: 前述全部；`packaging/build_exe.py --skip-integrate`（集成由外部 cmdlet 完成）

- [x] **Step 1: 集成前端**：PowerShell cmdlet 把 `webui/dist/*` 覆盖到 `src/bpi_vif_manager/webapp/static/`（子进程复制在 src/ 下受限，用 Copy-Item）
- [x] **Step 2: 重建 exe**：`& '.build-venv\Scripts\python.exe' packaging\build_exe.py --skip-integrate --out "$env:USERPROFILE\Desktop"`，标签检查 OK
- [x] **Step 3: 冒烟验收**：桌面 exe 启动（--no-browser --port 8820）→ `/api/state` 200 → `/api/simulation/status` 形状正确（未连接时 rows 空）→ POST start 未连接得错误信封（非 500）→ shutdown 干净退出码 0
- [x] **Step 4: 全量回归**：`pytest tests -q` 全绿；README 更新含默认 URL/限速/并发上限 200 说明
