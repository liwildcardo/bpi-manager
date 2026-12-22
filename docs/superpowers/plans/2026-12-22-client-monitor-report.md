# 客户端挂载监控报告 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**目标**　用户可以按作用域和挂载期间生成一份 Markdown，查看客户端监控数据与逐次业务结果。

**架构**　在现有 SQLite 中追加结构化挂载和下载尝试记录。报告在同一只读快照内读取这些记录及现有采样，按证据粒度归属和统计。原有导出页面切换为报告入口，复用后台 Job 和文件路径结果界面。

**技术栈**　Python ≥3.10、FastAPI、SQLite WAL、React/TypeScript、pytest、Vite。

**Spec**　[客户端挂载监控报告设计](../specs/2026-12-22-client-monitor-report-design.md)。执行前先读两份文档。

## 全局约束

- 使用现有数据目录、SQLite、任务系统和构建链。升级采用追加式 schema，保持已有采样、事件和 CSV 调用可用。
- 挂载边界来自有效配置观测。原始样本按 MAC 与区间匹配，分钟汇总只作为历史视图。缺测与实测失败分开统计。
- 固定请求作用域、时间与显示名；单份 Markdown 为 UTF-8、UTC 时间、稳定排序； SQLite 分批读取的批大小沿用 500。
- 使用现有持久化线程安全方式。设备通信和 Markdown 写入均在会话锁外。日志、凭据和完整目标 URL 不进入报告。
- 自动化用临时 SQLite、假设备和可控时钟。设备上的业务验收使用独立测试客户端及明确授权。

## 文件职责

| 文件 | 责任 |
| --- | --- |
| `src/bpi_vif_manager/webapp/report_model.py` | 报告记录的类型和规范化客户端身份 |
| `src/bpi_vif_manager/webapp/monitor.py` | 附加表、写入、保留期和共享只读快照 |
| `src/bpi_vif_manager/{wireless_manager,wired_manager}.py` | 提供明确区分不可用与空清单的配置投影 |
| `src/bpi_vif_manager/webapp/{session,ops,fleet}.py` | 将可靠的创建、删除及发现结果持久化 |
| `src/bpi_vif_manager/webapp/simulation.py` | 将下载尝试状态与观测值持久化 |
| `src/bpi_vif_manager/webapp/monitor_report.py` | 数据归属、统计、Markdown 和文件发布 |
| `src/bpi_vif_manager/webapp/app.py` | 固定报告参数、提交任务并返回错误及结果 |
| `webui/src/components/{LogsTab,TopBar}.tsx`、`webui/src/fleet-api.ts`、`webui/src/i18n/translations.ts` | 报告入口、筛选、结果和文案 |

## 审查重点

- 同设备的有线与无线客户端共享编号，两台设备共享编号，删除后同 MAC 复用。覆盖任务 1、2 和 4。
- 删除操作返回时 UCI 可能仍含待提交的变更，迟到的快照可能跨越断连。覆盖任务 2。
- 旧分钟数据会合并同分钟的不同挂载。窗口边界和保留分界必须保持无重叠。覆盖任务 4。
- 仿真终态可能晚于报告截止时间，应用重启也可能与另一个正在采集的实例重叠。覆盖任务 3 和 4。
- 本地文件并发生成、写失败、Markdown 特殊内容和作用域在排队后改变。覆盖任务 4、5 和 6。

### 任务 1　挂载与业务记录存储

**文件**　新建 `src/bpi_vif_manager/webapp/report_model.py`、`tests/test_report_store.py`，修改 `src/bpi_vif_manager/webapp/monitor.py`。

**接口**

- `ClientIdentity(index: int, mac: str, *, radio: str = '', ssid: str = '', bssid: str = '', vlan_id: int | None = None)`。设备 ID 和类型由调用方提供。`ConfiguredInventory` 为含 `identities: list[ClientIdentity]` 和 `complete: bool` 的结构。
- `MonitorStore.observe_mounts(device_id: str, client_type: str, identities: Sequence[ClientIdentity], *, observed_at: float, source: str, complete: bool) -> dict[int, str]`。返回本次确认打开的 `index -> mount_id`。`complete=False` 只增补已知身份。`created` 事件仅包含新建客户端。完整快照可关闭已确认消失的条目。
- `MonitorStore.find_mount_id(device_id: str, client_type: str, index: int, mac: str, at: float) -> str | None`。只能返回唯一匹配且包含 `at` 的 ID。
- `BusinessAttempt` 字段对应 Spec 的业务仿真段，另含 `device_id`、`client_type`、`index`、`mac` 和可空 `mount_id`。`MonitorStore.write_business_attempts(attempts: Sequence[BusinessAttempt]) -> None`。
- `MonitorStore.report_snapshot() -> ContextManager[sqlite3.Connection]`。独立只读连接上开始一次读事务，供多个报告查询共享。
- `samples.report_mount_id TEXT NULL`、`samples.report_observed_at REAL NULL`。原始样本批量插入时读取这两个内部键，现有 `SAMPLE_COLUMNS` 对应的 API、旧 CSV 和分钟汇总列保持原契约。

- [ ] 加入 `test_mount_identity_reuse_and_partial_snapshot`。无线 A/0 于 `100` 创建、`120` 关闭，同 MAC 于 `130` 再创建，断言两个 ID 不同且 `at=120` 无匹配。有线 A/0 和无线 B/0 独立。`complete=False` 空快照不关闭客户端。
- [ ] 加入 `test_report_schema_upgrades_existing_db_and_retains_open_mount` 与 `test_report_snapshot_has_consistent_rows_while_writes_continue`。用已有数据文件升级再打开后，CSV 和监控读到原样本，原始表的新列对旧行为 `NULL`。插入带标记的原始行并核对只读查询可见新字段。时钟超过 30 天后裁剪过期终态、过期未确认业务和关闭挂载，并保留打开的挂载。只读快照在并发插入前后返回同一结果，新的快照能看到新记录。
- [ ] 运行 `python -m pytest tests/test_report_store.py -q`，确认加表与接口前失败。
- [ ] 添加 `client_mounts`、`business_attempts` 与设备／类型最近完整观察记录，幂等增加原始采样内部列。按设备、类型、编号对开放挂载设唯一约束。按身份和时间索引查询；同一观察重复提交保持幂等，旧完整快照不能覆盖新观察。业务尝试按 `attempt_id` 批量 upsert，终态不会回退；30 天裁剪保留仍打开的挂载。
- [ ] 运行 `python -m pytest tests/test_report_store.py tests/test_monitor.py tests/test_export.py -q`，预期通过。
- [ ] 独立提交存储层改动，消息 `feat: persist client mounts and business attempts`。

### 任务 2　记录客户端挂载生命周期

**文件**　修改 `src/bpi_vif_manager/wireless_manager.py`、`src/bpi_vif_manager/wired_manager.py`、`src/bpi_vif_manager/webapp/{ops,session,fleet,monitor}.py`；新增覆盖到 `tests/test_web_session.py`、`tests/test_fleet.py`、`tests/test_monitor.py`。

**接口**

- 两个管理器各增加 `get_configured_clients() -> ConfiguredInventory | None`。复用现有 UCI 字段，`None` 表示读取或顶层结构校验失败。有无法确认身份的条目时返回已知身份及 `complete=False`。只有 `complete=True` 且清单为空表示确认无配置。
- `ops.run_create_vifs` 和 `ops.run_create_wired` 加可选 `on_created: Callable[[ClientIdentity], None] | None = None`，现有返回值沿用。成功创建并应用后、等待 IP 前调用。
- `DeviceSession.set_report_store(store: MonitorStore | None) -> None`。`FleetManager.session()` 与 `attach_monitor()` 为已有、后建会话安装存储。会话保留连接代次作为设备观察的所有权检查。
- `DeviceSession.report_sample_snapshot() -> tuple[list[dict], list[dict]]`，分别返回无线和有线缓存状态副本，包含确认时绑定的 `report_mount_id` 内部值。`DeviceSession.is_report_mount_current(client_type: str, index: int, mount_id: str) -> bool` 只查询当前会话已确认的挂载映射。`MonitorSampler._build_rows` 使用一致的副本和 worker 取得身份时的 `report_observed_at`，并在完成探测后复核挂载标记。

- [ ] 增加 `test_create_observes_mount_before_dhcp`、`test_create_batch_reconciles_committed_residuals` 与 `test_delete_reconciles_only_confirmed_absence`。断言成功应用后第一轮 DHCP 前已看到 mount ID；批次结束时已经回滚的尝试无记录，成功提交但回滚失败而残留的真实配置标记为发现。模拟一次删除已成功、另一次删除报错且仍在完整清单中，后一挂载仍开放。读取异常和已有暂存删除的失败提交场景不关闭挂载。
- [ ] 增加 `test_reconnect_refresh_and_stale_inventory_do_not_split_mount`。模拟更换 IP、断开管理连接、同 MAC 重新发现、旧轮询迟到；记录只保留一条。再以有效快照移除该客户端，断言关闭原因及边界。覆盖手动刷新和成功的退出清理。
- [ ] 增加 `test_sample_spanning_same_mac_remount_is_unassigned`。暂停探测，移除再创建同编号同 MAC 的 VIF，恢复探测后原有采样仍写入，`report_mount_id` 为 `NULL`。随后采样链接新 ID，`report_observed_at` 使用设备 worker 观察时间，既有 `ts` 仍用整轮时间。
- [ ] 运行上述测试筛选，确认挂载数据缺失导致失败。
- [ ] 将创建回调接入会话。连接发现、手动刷新、创建批次收尾、已提交的删除和退出清理之后读回配置并调用 `observe_mounts`。完整快照的开始时间用于比较观察次序；存在失败提交或未确认应用的类型，即使暂存视图为空也只允许登记已确认提交的存在项。使用既有 manager／连接代次复核远程读取；同一连接的观测倒序由存储丢弃。存储故障记录诊断，正常设备任务继续运行。
- [ ] 让缓存状态生产者在会话锁内为能确认的客户端绑定挂载 ID。删除、替换和断开使对应缓存标记失效。采样器从同一份快照读取身份和标记，后续不按编号重新补配 ID；无法复核时写空标记与观察时刻。
- [ ] 运行 `python -m pytest tests/test_web_session.py tests/test_fleet.py tests/test_wireless_manager.py tests/test_wired_manager.py tests/test_monitor.py -q`，预期通过。
- [ ] 独立提交生命周期采集，消息 `feat: record confirmed virtual client mount boundaries`。

### 任务 3　记录真实业务尝试与重启后的终态

**文件**　修改 `src/bpi_vif_manager/webapp/{simulation,session,fleet}.py`，扩展 `tests/test_web_simulation.py` 和 `tests/test_report_store.py`。

**接口**　`SimulationSession.__init__` 增加可选 `report_sink: Callable[[Sequence[BusinessAttempt]], None] | None = None` 和 `resolve_mount: Callable[[int, str, float], str | None] | None = None`。保持既有下载启动返回值与 SSE `sim-progress` 负载契约。

- [ ] 增加 `test_business_attempts_survive_next_run_and_restart`。第一轮写入出队、成功和 curl 退出码 0，第二轮开启后第一轮仍可读。再用两个存储实例和一个有进度但尚未结束的条目模拟新实例启动，断言该条目的最后观察保留，仍未确认退出码和完成流量。
- [ ] 增加 `test_download_history_records_failure_stop_and_hostname_only`。覆盖失败退出码 28、排队后停止、启动错误和跳过对象。输入 `https://demo:token@example.com/file?secret=x` 后，持久记录的目标只有 `example.com`。
- [ ] 运行新增仿真测试并确认原实现缺少下载历史。
- [ ] 在实际排队时生成 `run_id` 和 `attempt_id`，解析所属挂载。在已知的出队、启动结果、轮询、失败和停止处提交观测。终态时间来自软件观察。保存当前接口 RX 增量的语义，启动时保留既有非终态观测。结果持久化失败进入应用诊断通道，仍维持实时 SSE 和原有下载任务语义。
- [ ] 运行 `python -m pytest tests/test_web_simulation.py tests/test_report_store.py tests/test_fleet_sim.py -q`，预期通过。
- [ ] 独立提交仿真采集，消息 `feat: record wireless and wired download attempts`。

### 任务 4　统计及写出 Markdown 报告

**文件**　新建 `src/bpi_vif_manager/webapp/monitor_report.py` 和 `tests/test_monitor_report.py`。

**接口**

- `ReportRequest(device_ids: tuple[str, ...], device_names: Mapping[str, str], client_type: str, start: float, end: float, accepted_at: float, expected_interval_s: float)`，作为作业不可变请求。
- `write_monitor_report(store: MonitorStore, request: ReportRequest, directory: Path, *, cancelled: Callable[[], bool]) -> ReportResult`。`ReportResult` 对应 Spec 的七个结果字段。生成失败抛出异常，取消转交现有取消处理。

- [ ] 写 `test_report_splits_mounts_and_labels_legacy_samples`。同编号同 MAC 在 `[100,120)`、`[120,140)` 两段挂载；第二段身份在 `report_observed_at=120` 采到，即使整轮 `ts=119` 也只归第二段。给第一段标记的边界点和未知代次样本进入未归属，升级前无标记的原始样本进入历史观测。含同编号的旧分钟不改变两个挂载的汇总和分母。
- [ ] 写 `test_report_preserves_missing_zero_and_counter_reset`。用至少一个全丢包、一个成功和一个缺测来验证已测次数、可达率和 RTT 分母。构造 `100 -> 160 -> 3 -> 23` 的连续同接口计数，断言有效增量为 `80` 字节；再加一个超过两个采样间隔的点，断言增量不变。连续两次 `disconnect` 只计一次从可观察状态进入断开的转移。
- [ ] 写 `test_report_retention_cut_and_clipped_business_attempt`。以非整分保留边界固定 `accepted_at`，断言边界 1 分钟只有一个来源，部分历史分钟被省略并写覆盖说明；文件不出现截止后才确认的下载成功结果，也不给裁切的下载分摊字节。没有终态的旧业务只显示最后已观察状态与「未确认结果」。
- [ ] 写 `test_report_atomic_output_and_markdown_escaping`。并发两份报告在同秒生成不同文件；注入写错误和取消后目录仅剩已完成文件。构造含换行、竖线和 HTML 的设备名与 SSID，检查报告表格仍合法且没有原始 HTML、凭据或日志正文。
- [ ] 运行 `python -m pytest tests/test_monitor_report.py -q`，确认渲染实现前失败。
- [ ] 在 `report_snapshot` 上按 500 行分批读取。按旧 `ts` 选取保留期数据源；原始查询使用设备观察时间（旧行回退到 `ts`）应用半开区间和类型过滤。用挂载标记、MAC 和观察时刻校验归属。历史块按整分钟读取并跳过与原始区间重叠的桶。用逐挂载／时间桶累积器和临时明细流输出正文，原始行处理后释放。生成概览、报告正文和历史表，按照 Spec 的分母、单位、状态和缺测规则渲染。目的地唯一名称通过排他预留保证，临时文件关闭后原子发布，失败和取消清理本次产物。
- [ ] 运行 `python -m pytest tests/test_monitor_report.py tests/test_report_store.py -q`，预期通过。
- [ ] 独立提交报表，消息 `feat: render lifetime monitoring reports as Markdown`。

### 任务 5　接入报告 Job 和当前导出页面

**文件**　修改 `src/bpi_vif_manager/webapp/app.py`、`tests/test_export.py`、`webui/src/fleet-api.ts`、`webui/src/components/{LogsTab,TopBar}.tsx`、`webui/src/i18n/translations.ts`、`README.md`。按项目发布流程更新 `src/bpi_vif_manager/webapp/static/`。

**接口**　`POST /api/fleet/monitor-report` 使用 Spec 请求结构。`apiMonitorReport(payload: MonitorReportPayload): Promise<JobInfo>` 沿用 `runJob`。`MonitorReportPayload` 含 `client_type`、可选 `from`、`to`；`MonitorReportResult` 含七个作业结果字段。页面沿用内部 `logs` 键与现有范围和复制控件样式。

- [ ] 在 `tests/test_export.py` 加入 `test_monitor_report_uses_accepted_scope_and_range`。在提交后改变作用域、设备显示名并推进时钟，延迟执行 Job 后验证报告仍使用接受时设备名、原作用域和截止时间。加入 `test_monitor_report_validation_and_empty_result`，覆盖空作用域、没有存储、部分时间参数、`NaN`、倒序范围、无交集及没有样本的有效范围。
- [ ] 运行新增 API 测试，确认新端点实现前失败。
- [ ] 实现 `FleetMonitorReportBody` 和路由。在 submit 前解析并固定时钟、作用域、显示名、监控间隔及实际范围。通过现有 Job 返回结果或一致的 `code` 错误。生效时间为 `min(to, accepted_at)`，最早有效时间为 `accepted_at - 30 天`。保留旧 CSV 路由及其测试。
- [ ] 替换可见的「日志导出」入口和页面表单，默认使用「挂载期间（可用历史）」，自定义时沿用现有日期控件。页面调用新端点，结果显示一个 Markdown 路径和报告数量，失败保留之前的成功结果，空作用域禁用。使用项目中英双语文案，中文报告内容按 Spec 的表头输出。README 对齐现有操作方式。
- [ ] 运行 `python -m pytest tests/test_export.py -q` 和 `pnpm --dir webui test:web`。运行 `pnpm --dir webui build` 及 `python packaging/sync_frontend.py`，确认生成的 `static/index.html` 引用新包。通过本地应用用临时数据完成界面验收，检查原有底部日志、日期筛选、任务状态与复制路径。
- [ ] 跑 `python -m pytest -q`、变更文件的 Ruff 检查和 `git diff --check`。核对新旧数据库、旧 CSV、Markdown 单文件和保留期行为均符合 Spec。独立提交界面与 API，消息 `feat: export client monitoring reports from the fleet UI`。
