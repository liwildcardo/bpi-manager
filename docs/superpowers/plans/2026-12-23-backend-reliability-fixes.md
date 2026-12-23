# 后端可靠性修复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal** — 修复复核确认的六项后端问题，覆盖退出清理、同设备有线和抓包操作竞争，以及监控报告的保留边界与缺测绘图。

**Architecture** — 应用退出由一个入口取得清理所有权。设备会话保留必要的退出清理引用，并在同一设备内仲裁有线操作和抓包启动。报告在 SQLite 只读快照里消除历史分钟与原始采样的重叠，并在流式聚合时保留每条曲线的采样连续性。

**Tech Stack** — Python 3.10+、FastAPI、SQLite、threading、pytest。

**Spec** — 本计划以 `f250ac8` 上已复现的六项问题为验收范围。现有契约见 [退出生命周期](../specs/2026-12-16-exit-lifecycle-single-instance-design.md)、[设备群组](../specs/2026-12-20-fleet-refactor-design.md)、[抓包保存路径](../specs/2026-12-14-capture-save-path-design.md)、[图表化监控报告](../specs/2026-12-23-visual-monitoring-report-design.md)及 [README](../../../README.md) 的退出清理、保留期部分。

## 全局约束

- 以 `f250ac8` 复现为基线。该版本已有 820 个 Python 测试通过。
- 使用模拟设备、假抓包线程、FastAPI TestClient 和临时 SQLite。并发测试用 `Event` 或 `Barrier` 固定顺序，使用有界等待，且在 `finally` 释放阻塞线程。
- 保留设备动作路由、请求体和成功响应结构，使用现有 `SessionError` 和错误信封表达忙碌。区分“已接受”与“完成清理”。
- 保留普通断开时设备配置、移除时失败保留设备记录、退出时尽力清理其余设备的行为。避免跨设备串行化或持有会话状态锁执行网络 I/O。
- 保留报告区间的左闭右开、原始采样 7 天、分钟汇总 30 天、单个 SQLite 只读快照、成对发布及取消回滚。报告趋势只使用精确归属数据。CSV 的历史拼接规则继续由 CSV 入口负责。
- 按任务独立验收。从任务 1 开始。任务 2 至 4 依次修改同一个 `DeviceSession`。任务 5 先于任务 6，以便最后一起验证报告采样查询。

## 文件分工

| 文件 | 职责 |
| --- | --- |
| `src/bpi_vif_manager/webapp/shutdown_guard.py`、`app.py` | 退出单次认领、后台清理与停止服务次序 |
| `src/bpi_vif_manager/webapp/session.py` | 设备引用所有权、有线操作互斥、抓包生命周期 |
| `src/bpi_vif_manager/webapp/ops.py` | 抓包在启动阶段响应取消并收尾 |
| `src/bpi_vif_manager/webapp/monitor_report.py` | 保留边界查询、报告观察顺序 |
| `src/bpi_vif_manager/webapp/report_charts.py` | 每条曲线的连续性与 SVG 分段 |
| `tests/test_shutdown_guard.py`、`test_web_api.py`、`test_web_session.py`、`test_monitor_report.py`、`test_visual_report_review.py` | 对应模块的回归测试，复用现有夹具 |

## 复查重点

- 旧设备引用与新连接交错时，清理及报告观察只能使用当前归属正确的引用。任务 2 验证。
- 自动退出与手动退出重叠时，后到入口不能提前停止服务。任务 1 验证。
- 有线操作异常、抓包第二频段启动异常都应释放忙碌状态，并保证已有操作可安全收尾。任务 3、4 验证。
- 同一分钟窗口的部分覆盖、无汇总行以及已有完整汇总分别处理。任务 5 验证。
- 聚合图的连续性取合并后的实际有效观测。另一个客户端补齐采样时，聚合曲线应保持连续。任务 6 验证。

### 任务 1 — 退出只执行一次，清理结束后停止服务

**文件** — `shutdown_guard.py`、`app.py`、`tests/test_shutdown_guard.py`、`tests/test_web_api.py`。

**接口** — `ShutdownGuard.begin_stopping() -> bool` 返回是否首次认领退出。保留 `POST /api/shutdown` 的 `{"stopping": true}` 和 `GET /api/ping` 的 `stopping` 字段。

- [x] 新增 `test_begin_stopping_claims_once_and_cancels_timer`。第一次认领返回 `True`，第二次返回 `False`，此前安排的 grace 回调不再执行。新增 `test_duplicate_shutdown_waits_for_first_cleanup` 和 `test_goodbye_and_shutdown_share_one_cleanup`。用事件阻塞第一轮设备清理，再发第二次请求或触发自动退出。断言清理调用一次，释放阻塞前停止钩子调用零次，释放后调用一次。
- [x] 执行 `python -m pytest -q tests/test_shutdown_guard.py tests/test_web_api.py -k "stopping or shutdown or goodbye"`，确认新用例在现有版本暴露重复清理或提前停止。
- [x] 在 guard 的同一个临界区内认领退出并解除待触发的定时器。自动退出和显式退出共用一个只在认领成功时启动后台线程的入口。停止钩子放在唯一清理线程的 `finally`。退出中的后续请求直接返回现有响应。
- [x] 重跑 `python -m pytest -q tests/test_shutdown_guard.py tests/test_web_api.py tests/test_monitor_api.py`，验证单次认领、SSE 客户端和 grace timer 原行为。
- [x] 在有提交授权时记录该任务，建议提交信息 `fix: run backend shutdown cleanup once`。（未获提交授权，修改保留在工作区。）

### 任务 2 — 断开后退出仍清理有线客户端与 WAN 标记

**文件** — `session.py`、`tests/test_web_session.py`。

**接口** — 新增 `DeviceSession._last_wired_manager: WiredManager | None`，供退出清理使用。保留 `disconnect()`、`shutdown()` 和 `cleanup_for_removal()` 签名。

- [x] 新增 `test_shutdown_cleans_wired_after_session_disconnect`，模拟残留有线客户端及 WAN 标记。断开时 `cleanup_all` 调用零次，退出时恰好一次。参数化验证只有 WAN 标记、没有客户端时同样清理。新增 `test_shutdown_uses_new_wired_manager_after_reconnect`，断开后重连新会话，断言只清理新连接所拥有的管理器。为模拟报告库增加退出清理后确认挂载关闭的断言。
- [x] 执行 `python -m pytest -q tests/test_web_session.py -k "shutdown or disconnect"`，确认断开后的有线清理缺失。
- [x] 在 `_on_connected()` 的所有权检查通过后同步安装当前及最后一个有线管理器。退出快照优先使用当前引用，断开时才回退。普通断开仍清掉活动引用。移除设备仍要求在线会话。对 `_observe_configured_mounts()` 的所有权复查使用同一引用选择规则，仅允许退出清理回退，保留连接代次和观察令牌检查。
- [x] 重跑 `python -m pytest -q tests/test_web_session.py tests/test_fleet.py tests/test_followup_review_fixes.py`。无线退出清理、LAN IP 切换期间保护和离线移除失败的策略继续通过。
- [x] 在有提交授权时记录该任务，建议提交信息 `fix: restore wired device state after disconnect on exit`。

### 任务 3 — 仲裁同设备的有线增删

**文件** — `session.py`、`tests/test_web_session.py`。

**接口** — 沿用 `create_wired()`、`delete_wired()` 和 `delete_all_wired()`。新增私有 `_wired_mutation() -> Iterator[WiredManager]` 上下文管理器，以及调用者已持有有线操作所有权的 `_delete_wired_indices(wired_manager, indices) -> dict`。

- [x] 新增 `test_overlapping_wired_creates_do_not_allocate_same_index`。第一个任务阻塞在发现已有编号后。第二个任务应得到忙碌错误，远端替身只记录一次 `create_client(0, ...)`，该动作结束后下次创建分配编号 1。
- [x] 新增 `test_wired_create_failure_releases_busy_state` 和 `test_wired_delete_all_uses_same_guard`。前者在准备阶段注入异常，随后可以启动新任务，且 `wired_op_in_progress` 已清除。后者在创建程序阻塞时发出删除全部，验证它没有读取旧索引列表或进入删除逻辑。
- [x] 执行 `python -m pytest -q tests/test_web_session.py -k "wired_create or wired_delete or overlapping_wired"`，确认旧实现会进入第二个任务。
- [x] 为每个会话设一个有线操作门闩，非阻塞认领，竞争者走现有忙碌错误路径。认领后验证当前有线管理器及 LAN IP 状态，再设忙碌标志。将准备、发现索引、网络配置、报告确认、状态刷新放在同一操作所有权内。用 `finally` 清理标志和门闩。删除全部调用共享内部删除逻辑，避免再次取锁。
- [x] 退出先设置已有关闭标志，再等当前有线操作交出所有权，最后执行设备清理。关闭期间后续有线动作应在进入配置逻辑前失败。复用受控阻塞测试验证清理不会先于有线任务结束。
- [x] 重跑 `python -m pytest -q tests/test_web_session.py tests/test_fleet.py tests/test_fleet_sim.py tests/test_followup_review_fixes.py`。
- [x] 在有提交授权时记录该任务，建议提交信息 `fix: serialize wired mutations per device`。

### 任务 4 — 抓包启动与回调绑定运行所有权

**文件** — `session.py`、`ops.py`、`tests/test_web_session.py`、`tests/test_fleet_sim.py`。

**接口** — 保留 `capture_start(save_dir, bands) -> dict`、`capture_stop(iface=None, stop_all=False) -> dict`。按设备建立启动认领。内部 stats/done 处理函数通过闭包附带该次运行的所有者引用。

- [x] 新增 `test_concurrent_capture_starts_only_open_one_run`。首个请求完成启动认领后阻塞，第二个同设备请求走 `capture_in_progress`。测试监控接口 `mon0`，断言仅一次 `CaptureRun.start()`。另一个设备可独立启动。
- [x] 新增 `test_stale_capture_done_keeps_current_owner` 和 `test_second_band_start_failure_releases_capture_reservation`。旧运行的 stats/done 不能覆盖新运行的计数或移除条目。第二频段的线程同步启动异常时，取消本次已启动的运行并释放认领。迟到回调不能碰到下一次运行。
- [x] 执行 `python -m pytest -q tests/test_web_session.py tests/test_fleet_sim.py -k "capture"`，确认旧实现允许重复启动或清错条目。
- [x] 在 `DeviceSession._lock` 内原子化检查及认领启动，释放锁后创建目录和准备抓包线程。双频段的完整启动期间维持认领。取锁变更 `captures`，仅当回调所有者与当前条目匹配时更新或删除。失败路径先撤销本次拥有的条目，再在锁外取消相关线程。必要时在 `CaptureRun.run()` 中补启动阶段取消检查，保证已创建的监控接口走现有收尾路径。
- [x] 重跑 `python -m pytest -q tests/test_web_session.py tests/test_fleet_sim.py tests/test_web_api.py`。已有设备区分文件名、状态字段和单接口停止用例继续通过。
- [x] 在有提交授权时记录该任务，建议提交信息 `fix: reserve capture runs and reject stale callbacks`。

### 任务 5 — 报告保留边界保住仍可用的原始样本

**文件** — `monitor_report.py`、`tests/test_monitor_report.py`。

**接口** — 保留 `_build_report(conn, request, cancelled, *, markdown_filename)`、报告返回字段和 CSV API。改变报告在保留边界分钟内选择原始行的条件。

- [x] 新增 `test_report_keeps_raw_samples_in_partial_retention_boundary_minute`。用 UTC 分钟起点 `base=1_800_000_000.0`，令 `accepted_at=base+30+RAW_RETENTION_S`，查询 `[base+31, base+55)`，插入精确归属的 `base+35` 和 `base+45` 两行。断言报告 `raw_samples == 2`、`rollup_rows == 0` 且两个观测进入趋势。
- [x] 新增 `test_report_counts_full_retention_boundary_minute_once`，查询覆盖整分钟且存在汇总，验证分钟汇总一次、重叠的原始行零次。再用两个不同客户端键验证只有一个键存在分钟汇总时，另一个键仍保留原始行。
- [x] 执行 `python -m pytest -q tests/test_monitor_report.py -k "retention"`，确认部分分钟现状返回 `0` 个原始样本和 `0` 个汇总。
- [x] 用实际 `raw_cutoff` 作为查询原始行的下界。保留报告只纳入完整窗口内分钟汇总的条件。仅当边界分钟的汇总已被纳入，且与原始行的 `(device_id, client_type, index)` 相同，才排除该键在同一分钟内的原始行。用同一个 SQLite 快照做判定。报告原始有效时间仍用 `COALESCE(report_observed_at, ts)` 限定左闭右开窗口。
- [x] Markdown 的“原始采样自”继续说明通常的分钟分界，在边界分钟回退读取原始行时补充说明。重跑 `python -m pytest -q tests/test_monitor_report.py tests/test_report_review_fixes.py tests/test_export.py`，确认现有完整分钟测试和 CSV 拼接均通过。
- [x] 在有提交授权时记录该任务，建议提交信息 `fix: retain raw report samples at the retention boundary`。

### 任务 6 — 时间桶内部长缺测也能断开曲线

**文件** — `report_charts.py`、`monitor_report.py`、`tests/test_visual_report_review.py`、`tests/test_report_charts.py`。

**接口** — 保留 `TrendAccumulator.add_sample(mount_id, row, observed_at)` 和 `render_line_chart_svg()`。给 `TrendPoint` 增加带默认值的桶内断档标记，保持既有构造方式兼容。

- [x] 新增 `test_gap_inside_bucket_breaks_both_connectors`。以 5 秒采样间隔和 60 秒桶输入 `50, 55, 60, 110, 115, 120, 125` 秒。断言保留三个桶的数据点，但中间桶的点不连接前后两桶。用 `50, 55, 60, 70, 80, 90, 100, 110, 120` 验证等于两个间隔时仍可连接。
- [x] 新增 `test_aggregate_gap_uses_samples_from_all_selected_mounts`。一个挂载在分钟内漏采，另一挂载在同一 DUT 持续按间隔采样，验证单挂载曲线断开而 DUT 和全局曲线仍连续。另验证只有 RTT 缺测时，断档发生在 RTT，成功率曲线仍连续。
- [x] 执行 `python -m pytest -q tests/test_visual_report_review.py tests/test_report_charts.py -k "gap or segment"`。原有桶间断点用例继续通过，新桶内场景应失败。
- [x] 让报告原始样本查询按观察时间全局排序，保留稳定的 `ts` 与 `rowid` 次序。让同一份指标有效性判定同时更新挂载、DUT、全局三个范围的聚合与连续性。每个范围、指标、桶只需首末有效时间、前一有效时间和桶内断档标记。超过 `2 * expected_interval_s` 即标记断档。DUT 和全局以交错后的实际观测判定，不能直接合并单挂载的断档布尔值。
- [x] 在 `_segments()` 内保留既有空桶和桶间断开规则。对含桶内断档的桶保留单独的数据点和读数，阻断与前后桶的两条连线。保留真实零值、数据事件与现有吞吐计数器校验。
- [x] 重跑 `python -m pytest -q tests/test_visual_report_review.py tests/test_report_charts.py tests/test_visual_report.py`，特别确认 `test_report_aggregates_samples_without_holding_every_row` 继续通过。连续性状态规模随范围和时间桶增长。
- [x] 在有提交授权时记录该任务，建议提交信息 `fix: break report trends across gaps within buckets`。

## 总体验收

- [x] 执行 `python -m pytest -q`，要求全量通过。
- [x] 对本计划涉及的 Python 源码和修改的测试执行 `ruff check`，执行 `git diff --check`。
- [x] 用临时 SQLite 重新生成一对 HTML 和 Markdown，确认边界样本、采样空档和曲线显示一致。确认旧报告文件与现有 CSV 行为均保留。
- [x] 汇报六项回归各自的测试结果。真实设备验证单独由使用者安排。
