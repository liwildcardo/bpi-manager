# 图表化监控报告 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 生成白色主题、以时间趋势图为主且不含成功失败判定的单文件 HTML 监控报告，同时保留 Markdown 证据文件。

**Architecture:** 新增纯 Python 趋势聚合与 SVG 图表模块，HTML 渲染器输出自包含报告，现有报告任务成对发布 HTML 与 Markdown。API 提供受限的本地打开操作，前端改为展示监测数据并提供打开 HTML 报告。

**Tech Stack:** Python ≥3.10、FastAPI、SQLite、原生 SVG、React/TypeScript、Vite。

**Spec:** [图表化监控报告设计](../specs/2026-12-23-visual-monitoring-report-design.md)。执行前先读两份文档。

## Global Constraints

- HTML 与 Markdown 不得出现“失败”“通过”“待确认”“PASS”或“FAIL”；“成功率”“成功探测”等指标名称允许出现。
- 使用白色背景、深色文字，图表适合浏览器阅读和打印。
- 不使用外部脚本、字体或图片，不新增运行依赖。
- 连接成功率、DUT/WAN RTT、DUT/WAN 丢包率和接口接收/发送速率必须按时间显示。
- 关联断开作为数据事件展示，不输出测试判定。
- “全部客户端”聚合窗口内所有有精确归属的 created 和 discovered 挂载，包括旧代次；legacy、未归属和旧分钟数据只作明确标注的证据。
- 同编号不同挂载代次分别显示；缺测显示为空档，不能按零值处理，超过两个采样间隔的空档不连接曲线。
- 时间桶沿用 ≤2 小时 1 分钟、≤24 小时 5 分钟、≤7 天 1 小时、其余 1 天的规则。
- 每个系列最多显示 480 个点，SVG 使用固定 viewBox、单位、图例和响应式宽度。
- HTML 与 Markdown 使用同一基本文件名，分别写入临时文件后成对原子发布；失败时清理本次产物，不覆盖已有报告。
- `ReportResult.path` 继续指向 Markdown，新增 `html_path`；现有 CSV 接口不变。
- “打开 HTML 报告”在运行工具的本机使用默认浏览器打开本地文件。
- 所有动态文本按 HTML 或 Markdown 语义转义，密码、完整业务 URL、查询参数和日志正文不得进入报告。

## Review Focus

- “成功率”允许出现，但“失败”“通过”“待确认”及英文判定词不得成为报告结论。任务 2 的 `test_reports_are_data_only_and_allow_success_rate_labels` 覆盖。
- created、discovered 和旧代次均可选择并进入默认聚合，legacy 与未归属数据不得伪装为精确挂载趋势。任务 1 的 `test_all_exact_mounts_are_selectable_and_legacy_stays_evidence_only` 覆盖。
- 缺测、零值、单点、双轴单位和长空档必须正确显示。任务 1 的 `test_svg_charts_preserve_gaps_units_and_single_points` 覆盖。
- 本地打开接口只能打开导出目录内符合命名规则的 HTML，路径穿越和其他文件类型必须拒绝。任务 3 的 `test_open_report_rejects_paths_outside_export_html_allowlist` 覆盖。
- 双文件发布失败时不得留下半成品或破坏旧报告。任务 2 的 `test_html_markdown_pair_publication_is_atomic` 覆盖。

---

### Task 1: 趋势聚合与 SVG 时间图

**Files:**
- Create: `src/bpi_vif_manager/webapp/report_charts.py`
- Test: `tests/test_report_charts.py`

**Interfaces:**
- Consumes: 原始采样 dict 序列、挂载 dict 序列、报告窗口和采样间隔。
- Produces:

```python
@dataclass(frozen=True)
class TrendPoint:
    x: float
    y: float | None

@dataclass(frozen=True)
class TrendSeries:
    key: str
    label: str
    unit: str
    color: str
    points: tuple[TrendPoint, ...]
    axis: Literal["left", "right"] = "left"
    dashed: bool = False

@dataclass(frozen=True)
class ChartEvent:
    at: float
    kind: str
    text: str

@dataclass(frozen=True)
class TrendCharts:
    success_rate: tuple[TrendSeries, ...]
    probe: tuple[TrendSeries, ...]
    throughput: tuple[TrendSeries, ...]
    events: tuple[ChartEvent, ...]

@dataclass(frozen=True)
class TrendSelection:
    key: str
    label: str
    device_id: str | None
    mount_id: str | None
    charts: TrendCharts

@dataclass(frozen=True)
class TrendReportData:
    dut_selections: tuple[TrendSelection, ...]
    client_selections: tuple[TrendSelection, ...]
    events: tuple[ChartEvent, ...]

def build_trend_report(
    rows: Sequence[Mapping[str, Any]],
    mounts: Sequence[Mapping[str, Any]],
    *,
    window_start: float,
    window_end: float,
    expected_interval_s: float,
) -> TrendReportData: ...

def render_line_chart_svg(
    title: str,
    series: Sequence[TrendSeries],
    *,
    y_min: float | None = None,
    y_max: float | None = None,
    right_min: float | None = None,
    right_max: float | None = None,
    events: Sequence[ChartEvent] = (),
) -> str: ...
```

- [ ] **Step 1: Write failing aggregation and SVG tests**

在 `tests/test_report_charts.py` 创建真实样本夹具，加入：

```python
def test_all_exact_mounts_are_selectable_and_legacy_stays_evidence_only():
    # created、discovered、同编号旧代次均有独立 selection；legacy/unassigned 不进入 mount selection

def test_svg_charts_preserve_gaps_units_and_single_points():
    # 缺测为 None、零值为 0、单点有 circle、左右轴单位正确、长空档产生多个 path segment

def test_success_rate_probe_and_throughput_series_use_expected_units():
    # success_rate 为 %，RTT 为 ms，loss 为 %，吞吐为 Mbps

def test_disconnect_event_is_rendered_on_svg_without_verdict_words():
    # SVG 含事件时间/“关联断开”，不含失败、通过、待确认、PASS、FAIL
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_report_charts.py -q`

Expected: FAIL，因为 `report_charts` 尚不存在。

- [ ] **Step 3: Implement trend aggregation and SVG rendering**

- 时间桶使用 `_bucket_size` 相同规则；空桶的 `y=None`，零值保持 `0.0`。
- 每个 selection 包含 success_rate、probe、throughput 三组 series 和关联断开事件。
- `render_line_chart_svg` 输出完整 `<svg>` 字符串，包含标题、单位、图例、坐标、断点、单点 circle 和事件虚线；不接受外部 href/src。
- 所有动态文本进行 XML/HTML 转义。

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_report_charts.py -q`

Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/report_charts.py tests/test_report_charts.py
git commit -m "feat: add monitoring trend aggregation and SVG charts"
```

---

### Task 2: HTML 报告与 Markdown 双文件发布

**Files:**
- Create: `src/bpi_vif_manager/webapp/report_html.py`
- Modify: `src/bpi_vif_manager/webapp/monitor_report.py`
- Modify: `src/bpi_vif_manager/webapp/report_verdict.py`（仅移除报告正文判定文案所需引用，不删除旧公共类型）
- Test: `tests/test_visual_report.py`
- Test: `tests/test_monitor_report.py`

**Interfaces:**
- Consumes: Task 1 的 `TrendReportData`、`TrendSelection`、`render_line_chart_svg`。
- Produces:

```python
def render_html_report(
    *,
    title: str,
    metadata_html: str,
    readouts: Sequence[tuple[str, str]],
    trend_data: TrendReportData,
    details_html: str,
    markdown_filename: str,
) -> str: ...
```

`ReportResult` 新增 `html_path: str = ""`；`ReportBuild` 新增 `html: str`、`trend_data: TrendReportData`。Markdown 正文改为中性数据报告，链接同目录 HTML。

- [ ] **Step 1: Write failing HTML, wording and atomic publication tests**

在 `tests/test_visual_report.py` 加入：

```python
def test_reports_are_data_only_and_allow_success_rate_labels():
    # HTML 与 Markdown 均无失败、通过、待确认、PASS、FAIL；成功率允许出现

def test_html_is_self_contained_white_theme_with_three_trend_charts():
    # 内嵌 SVG、白色 CSS、无外部 script/link/img，包含连接成功率、探测和吞吐图

def test_html_client_data_is_safe_json_and_generation_specific():
    # 同编号多代次分别存在，恶意文本不能逃逸 script

def test_html_markdown_pair_publication_is_atomic():
    # 两文件同基本名；第二文件写失败时两个新文件均被清理，已有旧报告不变

def test_result_path_remains_markdown_and_html_path_is_added():
    assert result.path.endswith(".md") and result.html_path.endswith(".html")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_visual_report.py -q`

Expected: FAIL，因为 HTML 报告和 `html_path` 尚不存在。

- [ ] **Step 3: Implement HTML rendering and dual publication**

- `report_html.py` 输出自包含 HTML，包含内联 CSS、关键读数、DUT/客户端选择器、三组 SVG 图、数据事件和详细证据。
- 内嵌 JSON 使用安全编码，原生 JavaScript 只切换 DUT/客户端数据，无网络请求。
- Markdown 保留范围、关键指标、客户端指标、挂载、历史、业务和未归属证据，不包含判定文字。
- `write_monitor_report` 分别写 HTML 与 Markdown 临时文件后成对 `os.replace`；任一步失败清理本次文件。
- 现有详细证据表继续经过 HTML/Markdown 转义。

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_visual_report.py tests/test_monitor_report.py -q`

Expected: PASS。更新旧测试中依赖成功/失败判定文字的断言，保留安全与兼容行为。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/report_html.py src/bpi_vif_manager/webapp/monitor_report.py src/bpi_vif_manager/webapp/report_verdict.py tests/test_visual_report.py tests/test_monitor_report.py
git commit -m "feat: generate white-theme HTML trend reports with Markdown evidence"
```

---

### Task 3: 本地打开 HTML 与中性结果卡

**Files:**
- Modify: `src/bpi_vif_manager/webapp/localfs.py`
- Modify: `src/bpi_vif_manager/webapp/app.py`
- Modify: `webui/src/fleet-api.ts`
- Modify: `webui/src/monitor-report.ts`
- Modify: `webui/src/components/LogsTab.tsx`
- Modify: `webui/src/i18n/translations.ts`
- Test: `tests/test_export.py`
- Test: `webui/scripts/monitor-report.test.mjs`
- Create: `webui/scripts/report-result-card.test.mjs`

**Interfaces:**
- Consumes: Task 2 的 `ReportResult.html_path`。
- Produces:

```python
def open_local_report(path: Path) -> None: ...
```

FastAPI 新增 `POST /api/fleet/monitor-report/open`，请求 `{"path": "<html_path>"}`，返回 `{"opened": true}`。前端新增 `apiOpenMonitorReport(path: string): Promise<void>`；`MonitorReportResult` 新增 `html_path: string`，结果卡显示数据读数而非判定数量。

- [ ] **Step 1: Write failing API and frontend tests**

在 `tests/test_export.py` 加入：

```python
def test_open_report_rejects_paths_outside_export_html_allowlist():
    # 目录外路径、相对路径、非 HTML、不存在文件均拒绝；合法报告只调用一次本地打开

def test_monitor_report_job_returns_html_path_and_neutral_data_fields():
    assert result["html_path"].endswith(".html")
    assert "failed_clients" in result  # 兼容旧字段，但报告正文不使用判定文字
```

在 `webui/scripts/report-result-card.test.mjs` 使用真实组件和 SSR 验证：

```javascript
// 显示成功率、RTT、丢包率、挂载数、原始样本数和打开 HTML 按钮
// 不显示 DUT 结论、通过客户端、失败客户端、待确认客户端
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_export.py -q`

Run: `pnpm --dir webui test:web`

Expected: FAIL，因为本地打开接口、`html_path` 前端字段和中性结果卡尚不存在。

- [ ] **Step 3: Implement local opening and neutral result card**

- `open_local_report` 只允许导出目录内存在且匹配 `fleet-monitor-report-*.html` 的文件；Windows 使用 `os.startfile`，其他平台使用 `webbrowser.open(path.as_uri())`。
- API 对非法路径返回明确错误，不执行打开。
- `readMonitorReportResult` 验证并保留 `html_path`。
- 结果卡显示 DUT/WAN/DNS/HTTP 成功率、RTT、丢包率、挂载数和原始样本数；移除判定数量。
- 提供“打开 HTML 报告”“复制 HTML 路径”“复制 Markdown 路径”，路径和错误提示双语。

- [ ] **Step 4: Run API and web tests**

Run: `python -m pytest tests/test_export.py -q`

Run: `pnpm --dir webui test:web`

Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add src/bpi_vif_manager/webapp/localfs.py src/bpi_vif_manager/webapp/app.py webui/src/fleet-api.ts webui/src/monitor-report.ts webui/src/components/LogsTab.tsx webui/src/i18n/translations.ts tests/test_export.py webui/scripts/monitor-report.test.mjs webui/scripts/report-result-card.test.mjs
git commit -m "feat: open HTML reports and show neutral monitoring data"
```

---

### Task 4: 全量构建与真实浏览器验收

**Files:**
- Modify: `README.md`
- Modify: `src/bpi_vif_manager/webapp/static/`
- Test: `tests/test_visual_report.py`

**Interfaces:**
- Consumes: 前三个任务的完整功能。
- Produces: 构建产物、操作文档和真实浏览器验收结果。

- [ ] **Step 1: Add final end-to-end assertions**

在 `tests/test_visual_report.py` 加入：

```python
def test_created_discovered_and_old_generations_are_selectable():
    # 所有精确归属挂载进入选择器，默认聚合包含旧代次

def test_events_and_chart_values_are_consistent_with_samples():
    # 断开时间、成功率、RTT、丢包率和吞吐与原始样本一致
```

- [ ] **Step 2: Run complete verification**

Run: `python -m pytest -q`

Run: `pnpm --dir webui test:web`

Run: `pnpm --dir webui build`

Run: `python packaging/sync_frontend.py`

Run: 变更 Python 文件的 `python -m ruff check` 和 `git diff --check`

Expected: 全部通过，静态资源与 `webui/dist` 内容一致。

- [ ] **Step 3: Update README**

说明 HTML 图表报告、Markdown 证据文件、白色主题、DUT/客户端趋势切换、数据事件、本地打开和打印方式，以及报告不包含成功失败判定文字。

- [ ] **Step 4: Validate through the real frontend**

分别生成“挂载期间”和“自定义时间段”，检查：

- 生成 HTML 和 Markdown 两个文件；
- 结果卡不显示成功失败判定，并能打开 HTML；
- 浏览器中白色主题、关键读数和三张趋势图正常；
- DUT 与客户端切换更新趋势；
- 断开事件与原始采样一致；
- 打印预览无重叠或溢出；
- 临时测试报告在验收后删除。

- [ ] **Step 5: Commit**

```bash
git add README.md src/bpi_vif_manager/webapp/static tests/test_visual_report.py
git commit -m "test: verify visual monitoring reports end to end"
```
