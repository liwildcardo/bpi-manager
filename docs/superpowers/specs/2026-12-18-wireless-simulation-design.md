# 无线客户端业务仿真设计（与有线客户端一致、独立运行）

日期：2026-12-18  
状态：已确认并实现  
规模：小型项目（后端会话隔离 + API/SSE 范围 + 前端复用 + 测试）

> 实现状态（2026-12-18）：本设计已确认并完成实现，实施计划 Task 1–5 全部完成（含测试与文档）；实现提交 `9ef40e7`..`79c7b07`（含文档与类型检查收尾）。

## 1. 意图与背景

虚拟有线客户端已经支持“大文件下载”业务仿真：按选中或全部客户端并行发起限速下载，显示逐客户端状态、已下载流量和瞬时速度，支持停止和删除终态行。

虚拟无线客户端目前只有创建、关联、DHCP、状态和策略路由能力，没有业务仿真入口。用户要求：

1. 无线客户端和有线客户端的业务仿真在前端 UI 上保持一致，方便操作。
2. 用户可以分别独立拉起无线客户端和有线客户端的业务仿真，两者不相互干扰。
3. 有线客户端支持的业务仿真类型，无线客户端也必须支持。

当前业务仿真类型只有“大文件下载”，因此本次以该类型作为首个实现，并保留后续扩展其他业务类型的接口。

## 2. 目标 / 非目标 / 反目标

### 目标

- 无线客户端支持与有线客户端一致的大文件下载仿真：按选中/全部执行、URL、单客户端限速、进度、停止、成功/失败、删除终态行。
- 有线和无线仿真可以同时运行，互不停止、互不覆盖状态、互不串进度。
- 前端复用同一个仿真面板，保证操作方式和展示一致。
- 无线下载流量真实经过对应 VIF：在 BPi 上执行 `curl`，绑定该 VIF 的 DHCP IP，并依赖无线策略路由选路。
- 不新增设备端依赖，不要求 netns，不改变无线关联/DHCP 语义。

### 非目标

- 不新增除“大文件下载”以外的业务类型。
- 不做断点续传、自动重试、HTTP 状态/文件完整性校验。
- 不做 per-client DNS 配置。
- 不改变无线 VIF 的创建、关联、DHCP、删除和重连语义。
- 不做有线/无线混合在同一轮仿真中运行。

### 反目标

- 不让有线操作停止无线仿真，或让无线操作停止有线仿真。
- 不共享 `/tmp` 状态文件、PID 文件或 SSE 进度范围。
- 不硬编码无线实际网卡名（如 `phy1-sta0`）。
- 不把下载放到 PC 侧执行。

## 3. 约束

- 设备为 BPi-R3 Mini / ImmortalWrt，原厂 BusyBox 无 `ip netns`、`unshare`、`nsenter`。
- 所有设备命令经 SSH 执行；`curl` 由 `firmware/setup.sh` 离线安装。
- 无线逻辑接口为 `vifN_net`，实际 netdev 需从 `network.interface dump` 的 `l3_device` 或 `device` 解析。
- 无线策略路由表号/优先级/metric 为 `2000+N`；有线为 `1000+N`。
- 现有 `SimulationSession` 使用全局 `/tmp/bpi-sim-status` 和 `/tmp/bpi-sim-pids`，不能直接被两个会话共享。
- 前端标签页访问后保持挂载，SSE 事件必须带客户端类型，否则两个面板会互相串数据。
- 现有测试覆盖有线/协议层，无线端到端尚无测试证据。

## 4. 方案比较

### 方案 A：单会话 + 客户端类型

复用现有 `SimulationSession`，增加 `wired/wireless` 类型和事件过滤。

- 优点：改动最小。
- 缺点：同一时刻只能运行一轮，不满足“有线和无线独立运行”。

### 方案 B：有线/无线独立会话（选定）

每类客户端拥有独立的 `SimulationSession`、状态文件、PID 文件、队列和 SSE 范围；前端共用同一个 `SimPanel`，通过 `kind` 区分。

- 优点：满足独立运行；下载执行器、队列、限速、进度、停止逻辑可复用；UI 保持一致。
- 缺点：需要拆分会话状态、API 范围和事件范围，测试面更大。

### 方案 C：统一运行器 + 复合键

一个运行器同时管理有线和无线目标，用 `(kind, index)` 区分。

- 优点：功能最灵活。
- 缺点：状态、并发、停止和 UI 分组都更复杂，当前需求下收益不大。

**选择方案 B。**

## 5. 设计

### 5.1 会话与状态隔离

`DeviceSession` 维护两个独立仿真会话：

- `wired_simulation`
- `wireless_simulation`

为兼容现有调用和测试，保留 `session.simulation` 作为有线会话的兼容别名；内部统一通过 `simulations` 字典按 `client_type` 访问。

每个会话拥有独立的：

- 运行状态和轮询线程
- 目标队列和进度行
- `/tmp` 状态文件和 PID 文件
- 并发上限（沿用现有 200）

建议状态文件命名：

- `/tmp/bpi-sim-wired-status`
- `/tmp/bpi-sim-wired-pids`
- `/tmp/bpi-sim-wireless-status`
- `/tmp/bpi-sim-wireless-pids`

停止一个会话只 kill 该会话 PID 文件中的进程，不影响另一个会话。

### 5.2 目标解析

新增按客户端类型解析目标的入口：

- `wired`：沿用现有 `WiredManager.get_client_statuses()`，目标接口为 `wclN`。
- `wireless`：结合无线关联状态、DHCP IP 和实际 netdev，生成 `DownloadTarget(index, actual_netdev, ip, mac)`。

无线目标至少要求：

- 已关联
- 有 IPv4 地址
- 能解析出实际 netdev

无 IP 或未关联的客户端跳过并计入 `skipped`，与现有有线语义一致。

### 5.3 流量计数解析

`parse_rx_bytes` 不再只接受 `wclN`，而是按本次目标接口名解析 `/proc/net/dev`，支持 `phyN-staM` 等实际无线网卡名，同时保留有线兼容。

`build_poll_command` 已支持任意接口名，可继续复用。

### 5.4 API 与 SSE 范围

仿真 API 增加客户端类型：

- `POST /api/simulation/start`
- `POST /api/simulation/stop`
- `GET /api/simulation/status`
- `POST /api/simulation/row/delete`

请求/查询参数使用 `client_type: "wired" | "wireless"`，默认 `wired` 以兼容现有调用。

SSE `sim-progress` 事件增加 `client_type`，前端面板只接收自己类型的事件。

启动前按类型补策略路由：

- `wired`：`WiredManager.ensure_policy_routes()`
- `wireless`：`WirelessManager.ensure_policy_routes()`

预检失败只记 WARN，不阻断启动，沿用现有语义。

### 5.5 前端 UI

复用同一个 `SimPanel`，增加 `kind: "wired" | "wireless"` 参数：

- 有线页传 `kind="wired"`
- 无线页传 `kind="wireless"`

面板保持一致：

- 业务类型下拉
- 预置链接
- URL 输入
- 单客户端限速
- 按选中执行 / 全部执行
- 停止
- 进度表：MAC、IP、状态、已下载流量、瞬时速度、删除终态行

锁语义按类型区分：

- 有线：`locks.wired || locks.lan_ip`
- 无线：`locks.vif || locks.lan_ip`

无线页需要把 `ClientTable` 的选中索引和全部索引传给 `SimPanel`，可通过提升状态或回调实现。

### 5.6 生命周期

- 断开连接、应用退出、LAN IP 变更：停止两个仿真会话。
- 删除/重连某类客户端：只停止该类型仿真，另一类型继续运行。
- 创建某类客户端时，若该类型仿真正在运行，先停止该类型仿真，避免 wireless restart 或 network reload 打断下载；另一类型不受影响。
- 无线重连/删除会重启 wireless 或 `ifdown/ifup`，因此必须先停止无线仿真，避免残留 `curl` 进程。

### 5.7 并发与资源

- 每类独立 200 并发上限。
- 无线实际并发还受每 radio 最大 STA 数限制（默认 19）。
- 两类同时运行时，总资源占用由用户控制；文档需提示 BPi 内存/CPU 风险。

## 6. 留给实现者

- 无线目标解析的具体方法名和返回结构。
- `parse_rx_bytes` 的最终签名和兼容策略。
- `ClientTable` 与 `WirelessTab` 之间选中状态的提升方式。
- 测试 fixture 的组织方式。
- 是否需要新增 i18n 文案。

## 7. 验证

- 后端单元测试：无线目标解析、实际 netdev 解析、无线策略路由预检、独立会话停止、状态文件隔离、SSE 类型过滤。
- 现有仿真测试保持通过。
- 前端类型检查和构建通过。
- 真机验证：有线和无线同时运行，互不停止；无线下载进度和成功/失败状态正确。
