# DUT 测试结论式监控报告 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将监控报告改为结论优先的精简 Markdown，按固定硬标准判定客户端和 DUT 是否通过本次测试。

**Architecture:** 新增独立判定模块，以结构化客户端证据计算客户端与 DUT 两级结论；报告生成器只收集判定所需证据并输出结论式 Markdown，不再展开原始样本和全量时间桶。API 冻结探测目标与范围模式，页面展示 DUT 结论和客户端结论数量。

**Tech Stack:** Python ≥3.10、FastAPI、SQLite、React/TypeScript、pytest、Vite。

**Spec:** [DUT 测试结论式监控报告设计](../specs/2026-12-23-dut-test-verdict-report-design.md)。执行前先读两份文档。

## Global Constraints

- 只有 `start_source=created` 的挂载参与判定；没有预期客户端清单，未创建挂载不判失败。
- 自定义时间段内所有测试周期内的 created 挂载分别判定；“挂载期间”模式下每个 `(device_id, client_type, index)` 只取最新 created 挂载，旧挂载仅作历史证据。
- 所有纳入判定的客户端都通过，DUT 才通过；任一失败则 DUT 失败，无有效样本或存在待确认客户端则待确认。
- 在线且有 IPv4 的样本比例 ≥95%，断开次数 =0；DUT/WAN/DNS 成功率 ≥95%，平均丢包率 ≤5%；配置 HTTP 时可达率 ≥95%。
- 每项必需检查至少 5 个有效采样，采样覆盖率 ≥90%；样本数按 `已归属原始样本数 ÷ max(1, floor(可观察时长 / 采样间隔) + 1)` 计算，上限为 1。
- DUT 网关始终检查，空目标表示自动解析的网关，无法解析则待确认。WAN、DNS 和 HTTP 是否适用由接受请求时冻结的探测目标决定。
- 下载尝试只在存在时参与判定：成功、退出码 0、截止前确认且 RX 增量大于 0 才通过；运行中、截止后确认或被窗口裁切则待确认。
- 失败优先于待确认；discovered、历史和未归属样本不参与判定，只进入证据摘要。
- 默认报告不逐条写原始样本，不输出全量分钟级时间桶；原始数据保留在 SQLite，现有 CSV 接口不变。
- 报告、Job、错误码、任务取消、写失败清理、唯一文件名、原子发布和 Markdown 转义保持现有约束。
- 不新增运行依赖，不控制 DUT，不增加 PDF、Excel、图表或阈值配置器。

## Review Focus

- “挂载期间”中旧挂载失败、最新挂载通过时不得因历史失败而误判 DUT 失败。任务 2 的 `test_lifetime_verdict_uses_latest_created_mount_per_client` 覆盖。
- 自定义时间段内多个 created 挂载必须分别判定，任一失败均可使 DUT 失败。任务 2 的 `test_custom_range_judges_every_created_mount` 覆盖。
- 开放挂载或截止后结束的挂载不能仅因未确认结束而待确认。任务 2 的 `test_open_mount_at_cutoff_can_pass_with_evidence` 覆盖。
- DUT 目标为空时仍检查自动解析的网关，无法解析必须待确认而不是不适用。任务 1 的 `test_blank_dut_target_is_required_and_unresolved_gateway_is_inconclusive` 覆盖。
- 历史和未归属数据不能制造通过结论，且原始样本数不能线性放大报告行数。任务 3 的 `test_legacy_data_cannot_create_pass_and_does_not_expand_report` 覆盖。

---

### Task 1: 客户端与 DUT 判定引擎

**Files:**
- Create: `src/bpi_vif_manager/webapp/report_verdict.py`
- Test: `tests/test_report_verdict.py`

**Interfaces:**
- Consumes: 无；该模块不依赖报告生成器，避免循环导入。
- Produces:

```python
Verdict = Literal["pass", "fail", "inconclusive"]
CheckStatus = Literal["pass", "fail", "inconclusive", "not_applicable"]

@dataclass(frozen=True)
class VerdictReason:
    code: str
    message: str
    actual: float | int | str | None = None
    threshold: float | int | str | None = None
    client_label: str | None = None

@dataclass(frozen=True)
class CheckResult:
    name: str
    status: CheckStatus
    message: str = ""
    actual: float | int | str | None = None
    threshold: float | int | str | None = None

@dataclass(frozen=True)
class ProbeEvidence:
    success: int
    valid: int
    average_loss: float | None

@dataclass(frozen=True)
class BusinessEvidence:
    attempt_id: str
    status: str
    exit_code: int | None
    observed_at: float
    finished_at: float | None
    rx_bytes_delta: int | None
    confirmed: bool
    clipped: bool

@dataclass(frozen=True)
class ClientEvidence:
    mount_id: str
    label: str
    device_id: str
    client_type: str
    index: int
    mac: str
    observable_start: float
    observable_end: float
    sample_count: int
    expected_interval_s: float
    online_samples: int
    valid_state_samples: int
    disconnect_count: int
    dut: ProbeEvidence
    wan: ProbeEvidence
    wan_required: bool
    dns_success: int
    dns_valid: int
    dns_required: bool
    http_reachable: int
    http_valid: int
    http_required: bool
    business_attempts: tuple[BusinessEvidence, ...]

@dataclass(frozen=True)
class ClientVerdict:
    status: Verdict
    checks: tuple[CheckResult, ...]
    reasons: tuple[VerdictReason, ...]

@dataclass(frozen=True)
class DutClientResult:
    label: str
    verdict: ClientVerdict

@dataclass(frozen=True)
class DutVerdict:
    device_id: str
    device_name: str
    status: Verdict
    passed: int
    failed: int
    inconclusive: int
    reasons: tuple[VerdictReason, ...]

def evaluate_client(evidence: ClientEvidence) -> ClientVerdict: ...
def evaluate_dut(
    device_id: str, device_name: str, clients: Sequence[DutClientResult]
) -> DutVerdict: ...
```

- [ ] **Step 1: Write the failing tests**

在 `tests/test_report_verdict.py` 创建独立测试夹具，覆盖以下行为：

```python
def test_client_passes_at_exact_threshold_boundaries():
    # online=19/20、DUT/WAN/DNS=19/20、平均丢包率 0.05、HTTP=19/20、样本 5、覆盖率 0.9
    assert evaluate_client(evidence).status == "pass"

def test_client_fails_on_disconnect_and_lost_probes():
    # 断开次数 1，或 DUT 成功率 0.949，或平均丢包率 0.051
    assert verdict.status == "fail"

def test_client_inconclusive_when_evidence_is_insufficient():
    # 样本 4 或覆盖率 0.899，且没有明确失败
    assert verdict.status == "inconclusive"

def test_client_business_attempts_are_required_only_when_present():
    # 无尝试为 not_applicable；成功+exit0+RX>0 通过；失败/RX0 失败；未确认或裁切待确认

def test_blank_dut_target_is_required_and_unresolved_gateway_is_inconclusive():
    # dut.success=0, dut.valid=0 时不是 not_applicable，而是 inconclusive
    assert "dut_gateway" in {check.name for check in verdict.checks}
    assert verdict.status == "inconclusive"

def test_dut_requires_all_clients_and_preserves_failure_reasons():
    # 全通过->pass；任一失败->fail；无失败但有待确认->inconclusive；无客户端->inconclusive
    assert dut.failed == 1
    assert dut.reasons
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_report_verdict.py -q`

Expected: FAIL，因为 `report_verdict` 和判定函数尚不存在。

- [ ] **Step 3: Implement the pure verdict engine**

在 `src/bpi_vif_manager/webapp/report_verdict.py` 实现上述类型和两个函数。使用固定常量：

```python
MIN_VALID_SAMPLES = 5
MIN_COVERAGE = 0.90
MIN_SUCCESS_RATE = 0.95
MAX_AVERAGE_LOSS = 0.05
```

覆盖率使用 `min(1.0, sample_count / max(1, floor(duration / interval) + 1))`。必需检查的实际值和阈值写入 `CheckResult`；失败优先于待确认，`not_applicable` 不进入 reasons。

DUT/WAN 有效探测的 `average_loss` 为 `None` 时无法完成丢包率判定，该检查必须为 `inconclusive`，不得显示通过。

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_report_verdict.py -q`

Expected: PASS，且没有警告。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/report_verdict.py tests/test_report_verdict.py
git commit -m "feat: add client and DUT test verdict engine"
```

---

### Task 2: 判定证据选择与报告数据构建

**Files:**
- Modify: `src/bpi_vif_manager/webapp/monitor_report.py`
- Test: `tests/test_dut_verdict_report.py`

**Interfaces:**
- Consumes: Task 1 的 `ClientEvidence`、`BusinessEvidence`、`ClientVerdict`、`DutClientResult`、`DutVerdict`、`evaluate_client`、`evaluate_dut`。
- Produces:

```python
def select_verdict_mounts(
    mounts: Sequence[Mapping[str, Any]],
    *,
    range_mode: Literal["lifetime", "custom"],
    start: float,
    end: float,
) -> list[dict[str, Any]]: ...

def build_client_evidence(
    mount: Mapping[str, Any],
    stats: MountStats,
    business: Sequence[BusinessEvidence],
    request: ReportRequest,
    observable_start: float,
    observable_end: float,
) -> ClientEvidence: ...
```

`ReportRequest` 新增 `range_mode: Literal["lifetime", "custom"]` 和 `probe_targets: ProbeTargets`；`ReportResult` 新增：

```python
verdict: Literal["pass", "fail", "inconclusive"]
passed_clients: int
failed_clients: int
inconclusive_clients: int
dut_verdicts: tuple[dict[str, Any], ...]
```

其中 `dut_verdicts` 每项包含 `device_id`、`device_name`、`status`、`passed`、`failed`、`inconclusive`。

同时定义供 Task 3 使用的内部结果：

```python
@dataclass(frozen=True)
class ReportBuild:
    markdown: str
    dut_verdicts: tuple[DutVerdict, ...]
    mounts: int
    raw_samples: int
    rollup_rows: int
    attempts: int
    report_from: float
    report_to: float
```

- [ ] **Step 1: Write failing integration tests for evidence selection**

在 `tests/test_dut_verdict_report.py` 用临时 SQLite 和真实 `MonitorStore` 创建挂载、样本与业务记录，加入：

```python
def test_lifetime_verdict_uses_latest_created_mount_per_client():
    # 同 device/type/index 的旧挂载失败、最新挂载通过时，DUT pass，旧失败仅在证据摘要

def test_custom_range_judges_every_created_mount():
    # 同索引两个 created 挂载一个失败一个通过时，DUT fail 且 failed_clients=1

def test_discovered_and_legacy_data_never_create_pass():
    # 只有 discovered/legacy 样本时 DUT inconclusive，不是 pass

def test_open_mount_at_cutoff_can_pass_with_evidence():
    # 开放挂载指标通过时 pass，同时报告含“尚未确认结束”

def test_same_mac_generations_are_separate_client_runs():
    # 同编号同 MAC 的两个 created 挂载分别出现在客户端结果中
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_dut_verdict_report.py -q`

Expected: FAIL，因为范围模式、结论字段和判定证据构建尚不存在。

- [ ] **Step 3: Implement selection and evidence collection**

- `select_verdict_mounts` 只选择 `start_source=created` 且 `started_at` 在 `[start, end)` 内的挂载。`custom` 全部返回；`lifetime` 按 `(device_id, client_type, index)` 取 `started_at` 最新项，并以 `mount_id` 稳定打破相同时间。
- `build_client_evidence` 从 `MountStats` 和业务记录构造 Task 1 的证据；`valid_state_samples` 只计 online/offline/disconnect，在线率分母仍使用全部已归属样本。
- 对 `selected_verdict_mounts` 调用 `evaluate_client`，按设备组装 `DutClientResult`，用 `request.device_names` 中的显示名调用 `evaluate_dut`。
- `ReportRequest.range_mode` 只接受 `lifetime` 或 `custom`，其他值抛 `ValueError`。
- 旧挂载、discovered、历史和未归属数据保留计数、首末时间与指标摘要，不进入客户端合格判定。
- 在报告构建结果中加入 DUT 列表和全局计数。全局 `verdict`：无 DUT 为 inconclusive；任一 DUT 失败为 fail；否则任一待确认为 inconclusive；否则 pass。

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_dut_verdict_report.py -q`

Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/monitor_report.py tests/test_dut_verdict_report.py
git commit -m "feat: collect evidence for DUT test verdicts"
```

---

### Task 3: 结论式 Markdown 与精简证据

**Files:**
- Modify: `src/bpi_vif_manager/webapp/monitor_report.py`
- Test: `tests/test_dut_verdict_report.py`
- Test: `tests/test_monitor_report.py`
- Test: `tests/test_report_review_fixes.py`

**Interfaces:**
- Consumes: Task 2 的 `ReportBuild`、`ClientVerdict`、`DutVerdict`。
- Produces: 无新增公共函数；`_build_report(...) -> ReportBuild`，`write_monitor_report` 返回扩展后的 `ReportResult`。

- [ ] **Step 1: Write failing report-format tests**

加入以下测试：

```python
def test_verdict_report_starts_with_dut_and_client_conclusions():
    # 首屏包含“测试结论”、DUT 名称、通过/失败/待确认和客户端结果

def test_report_has_no_raw_sample_or_minute_bucket_sections():
    assert "原始采样明细" not in text
    assert "#### 时间分段" not in text

def test_failure_reasons_show_actual_values_and_thresholds():
    # 例如“WAN 成功率 82.1%，低于 95%”同时包含实际值和阈值

def test_legacy_data_cannot_create_pass_and_does_not_expand_report():
    # 插入 1000 条历史样本；raw_samples=1000，报告行数 <100，且 DUT 不通过

def test_open_mount_at_cutoff_is_a_note_not_automatic_inconclusive():
    assert "尚未确认结束" in text
    assert "客户端结论 | 通过" in text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_dut_verdict_report.py tests/test_monitor_report.py -q`

Expected: FAIL，因为当前 Markdown 仍按挂载和时间桶组织，且没有 DUT 结论区。

- [ ] **Step 3: Replace the report body with conclusion-first Markdown**

报告固定使用以下章节：

1. `# DUT 测试报告`
2. `## 测试结论`：每 DUT 一行结论与通过/失败/待确认数量，随后列出失败和待确认客户端。
3. `## 客户端结果`：每纳入判定的挂载一行，显示编号/MAC、结论、关联/DHCP、DUT/WAN/DNS/HTTP/下载、样本数、覆盖率和原因。
4. `## 异常与待确认详情`：失败在前，待确认在后，写明实际值、阈值和原因。
5. `## 证据摘要`：报告窗口、作用域、原始/历史/未归属计数、业务计数、客户端观测时段、主要 IP、未确认结束及数据空档。

删除原始采样明细和全量时间桶输出。所有动态文本继续使用现有 `_md` 转义。更新 `tests/test_monitor_report.py` 和 `tests/test_report_review_fixes.py` 中依赖旧章节的断言，保留 Markdown 注入、原子发布、保留期和统计测试。

- [ ] **Step 4: Run report suites to verify they pass**

Run: `python -m pytest tests/test_report_verdict.py tests/test_dut_verdict_report.py tests/test_monitor_report.py tests/test_report_review_fixes.py -q`

Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/monitor_report.py tests/test_dut_verdict_report.py tests/test_monitor_report.py tests/test_report_review_fixes.py
git commit -m "feat: render concise DUT verdict monitoring reports"
```

---

### Task 4: API 与报告页面结论摘要

**Files:**
- Modify: `src/bpi_vif_manager/webapp/app.py`
- Modify: `webui/src/fleet-api.ts`
- Modify: `webui/src/components/LogsTab.tsx`
- Modify: `webui/src/monitor-report.ts`
- Modify: `webui/src/i18n/translations.ts`
- Modify: `tests/test_export.py`
- Modify: `webui/scripts/monitor-report.test.mjs`

**Interfaces:**
- Consumes: Task 2/3 的 `ReportRequest.range_mode`、`ReportRequest.probe_targets`、`ReportResult` 新字段。
- Produces: 更新后的 `MonitorReportResult` 和页面结论摘要；请求路径、Job 提交与文件发布接口不变。

- [ ] **Step 1: Write failing API and frontend tests**

在 `tests/test_export.py` 加入：

```python
def test_monitor_report_freezes_probe_targets_and_range_mode(api, monkeypatch):
    # 修改 monitor_config.targets 和 body.from/to，验证 Job 仍使用接受时的 ProbeTargets 与 range_mode

def test_monitor_report_job_returns_dut_verdict_summary(api):
    # Job.result 含 verdict、passed_clients、failed_clients、inconclusive_clients、dut_verdicts
```

在 `webui/scripts/monitor-report.test.mjs` 加入：

```javascript
// valid result 包含 verdict、passed_clients、failed_clients、inconclusive_clients、dut_verdicts
// 缺字段、非法状态或负计数时 readMonitorReportResult 抛错
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_export.py -q`

Run: `node webui/scripts/monitor-report.test.mjs`

Expected: FAIL，因为探测目标/范围模式冻结和结论结果字段尚不存在。

- [ ] **Step 3: Implement API and UI integration**

- `app.py` 在接受请求时从 `fleet.monitor_config["targets"]` 构造 `ProbeTargets`，固定 `range_mode="lifetime"`（未提供 from/to）或 `"custom"`（提供 from/to），并写入 `ReportRequest`。
- `fleet-api.ts` 的 `MonitorReportResult` 增加 `verdict`、`passed_clients`、`failed_clients`、`inconclusive_clients`、`dut_verdicts`。
- `readMonitorReportResult` 验证新字段与每个 DUT 的 `device_id`、`device_name`、`status` 和三个计数。
- `LogsTab.tsx` 的结果卡显示 DUT 结论以及通过/失败/待确认数量，路径和复制按钮保持不变。
- `translations.ts` 增加中英双语的“通过 / 失败 / 待确认”、DUT 结论和各计数文案。

- [ ] **Step 4: Run API and web tests**

Run: `python -m pytest tests/test_export.py -q`

Run: `pnpm --dir webui test:web`

Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/app.py webui/src/fleet-api.ts webui/src/components/LogsTab.tsx webui/src/monitor-report.ts webui/src/i18n/translations.ts tests/test_export.py webui/scripts/monitor-report.test.mjs
git commit -m "feat: show DUT verdicts in report job results"
```

---

### Task 5: 文档、构建与真实前端验收

**Files:**
- Modify: `README.md`
- Modify: `src/bpi_vif_manager/webapp/static/`
- Test: `tests/test_dut_verdict_report.py`

**Interfaces:**
- Consumes: 前四个任务的完整报告与页面行为。
- Produces: 文档化操作说明、构建产物和真实前端验收结果。

- [ ] **Step 1: Add final end-to-end assertions**

在 `tests/test_dut_verdict_report.py` 加入：

```python
def test_lifetime_and_custom_reports_have_correct_scope_and_no_raw_dump():
    # 两种 range_mode 的挂载选择符合 Spec，报告均无原始采样明细和全量时间桶

def test_failure_and_inconclusive_clients_appear_in_correct_sections():
    # 失败在异常区，待确认在待确认区，DUT 计数与客户端行一致
```

- [ ] **Step 2: Run the complete verification set**

Run: `python -m pytest -q`

Run: `pnpm --dir webui test:web`

Run: `pnpm --dir webui build`

Run: `python packaging/sync_frontend.py`

Run: `python -m ruff check`（所有变更 Python 文件）和 `git diff --check`

Expected: 全部通过，`static/index.html` 引用当前构建包。

- [ ] **Step 3: Update README**

说明报告现在先展示 DUT 和客户端通过/失败/待确认，列出判定阈值、自定义与“挂载期间”的范围差异，以及原始数据仍在 SQLite、旧 CSV 接口保持可用。

- [ ] **Step 4: Validate through the real frontend**

使用当前本地应用和独立浏览器配置，分别点击“挂载期间”和“自定义时间段”生成报告。检查：

- 首屏有 DUT 结论和失败原因；
- 客户端结果与 DUT 计数一致；
- 自定义范围与选择的时间一致；
- 报告无原始采样明细和全量时间桶；
- 文件路径、复制和任务状态正常；
- 临时测试报告在验收后删除。

- [ ] **Step 5: Commit**

```bash
git add README.md src/bpi_vif_manager/webapp/static tests/test_dut_verdict_report.py
git commit -m "test: verify DUT verdict reports end to end"
```
