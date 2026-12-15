# BPi VIF Manager Web 版设计文档

日期：2026-11-07
状态：已定稿（用户委托全流程，直接进入实现）

## 1. 意图与背景

现有 `bpi-vif-manager` 是 PySide6 桌面工具，管理 Banana Pi BPI-R3 Mini
(ImmortalWrt/OpenWrt) 的虚拟无线客户端 (STA VIF)、虚拟有线客户端、抓包与
系统维护。用户要求做一个**功能完全相同**的 Web 工具：

- GUI 更现代，符合 Web 应用风格
- 功能与现有 GUI 工具对齐（不增不减，行为一致）
- 最终封装为 Windows exe，双击即用、开箱即用

## 2. 现有 GUI 功能清单（对齐基准）

连接栏：BPi 地址 / 用户名 / 密码 / 连接·断开 / 语言切换（en/zh）。

Tab 1「系统信息 System」：
- 设备信息：型号 / 系统（发行版+版本）/ 内核（`system.board`）
- 系统状态：运行时间 / CPU 负载 / 内存 / 存储（`system.info`）
- 温度：CPU / WiFi 2.4G / WiFi 5G（SSH sysfs）
- 风扇控制：自动 / 开 / 关（无风扇硬件时隐藏；连接后默认 auto）
- LAN 网络：当前 LAN IP、新 LAN IP、应用（写 UCI → network reload + dnsmasq
  restart → 探测新地址重连；写失败/重连失败分支提示不同）
- 软件包安装：选择含 .apk 的目录 → 逐个 SSH 上传 /tmp → `apk add --no-network
  --allow-untrusted` 离线安装

Tab 2「虚拟无线客户端 Virtual Wireless Clients」（左：客户端列表，右：扫描）：
- 左表：勾选、接口名称、Radio、频段、MAC、IP、状态（online/offline/disconnect）；
  删除选中、全部删除、重连、手动刷新、轮询间隔（默认 10s）
- 右侧：Radio 选择（显示 `phy0 (2.4G chN)`）、扫描；AP 表（SSID/BSSID/信道/
  信号/加密，可排序）；选中 AP 自动匹配加密方式；加密下拉（Open/WEP/WPA-PSK/
  WPA2-PSK/WPA/WPA2-PSK/WPA3-SAE/WPA2/WPA3-SAE）、密码、数量（1..max_stas）、
  「创建无线客户端」批量创建
- 行为：硬件上限（每 radio max_stas，来自 `iw list`）校验；扫描前校验上限；
  同一时间仅一个 VIF 操作；随机本地管理 MAC `02:xx:..`；逐个创建 → 等关联
  （30s，500ms 轮询）→ DHCP（3 次 × 5s）→ 逐个结果日志（online/offline/
  disconnect）；VIF 状态由 iwinfo assoclist（关联真值）+ 接口 IP 共同判定；
  连接时发现残留 VIF 并续编 index；断开不清设备、退出时清理（closeEvent
  清理 VIF 与有线客户端，LAN IP 变更中跳过）

Tab 3「虚拟有线客户端 Virtual Wired Clients」：
- 数量、VLAN ID（可选 1-4094）、创建；表（序号/VLAN/MAC/IP/状态）；
  删除选中/全部删除、刷新、轮询间隔
- 行为：`ensure_wan_suppressed`（保留 wan 标记）→ 逐个创建 + `network reload`
  → 等 DHCP（30s，2s 轮询）；删除后无残留 wcl_* 时还原 wan；探测失败降级为
  保留当前视图

Tab 4「抓包 Capture」：
- 配置：2.4G (phy0)/5G (phy1) 各自勾选、信道、带宽（HE20/HE40/HE80/HE160）、
  保存路径（PC 本地目录）、开始/停止
- 状态表：接口、状态（Capturing/Stopped/Idle）、信道、包数、大小
- 行为：SSH 创建 monitor（mon0/mon1）→ 设信道 → tcpdump 流式写本地 pcap
  （文件名 `capture_{2g,5g}_<ts>.pcap`）→ 实时统计（包数按 ~200B/帧估算）

底部日志面板：时间戳 + 级别 + 消息（INFO/WARN/ERROR）。

通用行为：
- 所有设备操作在后台线程执行；LAN IP 变更窗口内拒绝其他设备操作（busy 提示）
- VIF/有线 轮询与操作解耦；操作期间禁用相关按钮
- 中英双语即时切换并持久化（`~/.bpi-vif-manager.json`）
- 退出时清理设备上的残留（VIF + 有线客户端 + wan 标记）

## 3. 目标 / 非目标 / 反目标

目标：
- 与上表逐项对齐，行为（超时、重试、锁、清理语义、日志文案）一致
- 现代 Web UI：响应式布局、卡片化、表格操作、即时反馈、SSE 实时日志
- exe 双击：启动本地服务（127.0.0.1）+ 自动打开默认浏览器；「退出」按钮
  触发与桌面版 closeEvent 相同的设备清理后关服
- 中英双语完整覆盖（沿用现有翻译表）

非目标：
- 不改动 BPi 端固件/协议；不改变核心模块（`ubus_client`、`wireless_manager`、
  `wired_manager`、`lan_ip`、`ssh_utils`、`capture_manager`、`models`）行为
- 不做多用户/远程多会话（单用户本地工具，与桌面版一致）
- 不保留 PySide6 GUI 的新功能开发（旧 GUI 保留不动，作为对照）

反目标：
- Web 版不得成为"简化版"：任何按钮/字段/提示缺失都是失败
- 不把密码发往除目标 BPi 之外的任何地方；密码仅存会话内存，不落盘
- exe 不得要求用户安装 Python/Node 或改防火墙

## 4. 约束

- Windows 10/11 目标机无 Python 环境：exe 必须自包含（PyInstaller）
- 核心模块经 SSH/ubus 访问设备，与桌面版共用同一实现以保证行为一致
- 抓包保存路径、APK 目录都是**运行 exe 的 PC** 上的路径（与桌面版语义一致）
- 旧 GUI 测试（pytest + PySide6）必须继续通过；核心模块保持 Qt-free

## 5. 备选方案

A. **Python FastAPI 后端 + React/Ant Design 前端，PyInstaller 打包**（选定）
   - 直接 import 现有 Qt-free 核心模块 → 功能对齐零风险；行为（重试/超时/锁）
     由同一份代码承载
   - 现代 Web UI 全部由前端实现，与"web 应用风格"要求匹配
   - exe = 本地服务 + 浏览器打开；单文件分发
   - 代价：打包体积（含 Python 运行时，~30-60MB）；浏览器标签页形态
B. Electron / Tauri（Node/Go/Rust 重写协议层）
   - UI 最"桌面"，但 ubus/SSH/UCI 全部重写，行为对齐风险大、周期长，舍弃
C. Flask + 服务端模板（Jinja/HTMX）
   - 打包最轻，但交互（实时日志、表格操作、批量进度）难以达到现代 Web 感，舍弃

呈现方式补充决策（builder call）：exe 启动后自动打开**默认浏览器**（而非内嵌
webview 窗口）。理由：零依赖（WebView2 运行时缺失的机器会失败）、多窗口/缩放/
移动端访问天然支持；UI 自身按 Web 应用风格设计。

## 6. 架构与关键决策

```
[exe (PyInstaller, windowed)]
   └─ uvicorn (127.0.0.1:8765, 端口占用自动+1)
        └─ FastAPI app
             ├─ DeviceSession   ← 移植 MainWindow 状态机（锁/轮询/清理语义）
             ├─ JobManager      ← 后台任务（对应 QThread workers，逻辑照搬）
             ├─ EventBus (SSE)  ← 日志 + 状态推送（对应 Qt Signal）
             └─ 静态资源 = React 构建产物 (webui/dist)
[React + Ant Design SPA] ←— REST(命令/查询) + SSE(日志/进度/统计)
```

- **DeviceSession**：单例设备会话，持有 WirelessManager/WiredManager、
  `vif_indices`、轮询器、互斥锁（vif_op / wired_op / lan_ip）、捕获句柄。
  `_on_*` 处理器逐条移植自 `main_window.py`，busy/上限/清理规则不变。
- **异步模型**：慢操作（连接、扫描、批量创建/删除/重连、有线创建/删除、
  LAN IP 变更、装包）作为 Job 后台执行，进度走 SSE；快读（系统信息/状态/
  轮询结果）同步 REST。轮询器在服务端运行，前端 2s 拉取缓存结果或收推送。
- **i18n**：沿用 `gui/i18n.py` 翻译表（复制到前端 `webui/src/i18n.ts` 与
  后端日志模板共享同一 key 集）；日志消息以 `{key, params}` 结构下发，前端
  按当前语言渲染（worker 明细行 `[i/total] ...` 保持原文）。
- **退出清理**：UI「退出」按钮 → POST /api/shutdown → 执行 closeEvent 等价
  清理（LAN IP 变更中跳过）→ 关闭 uvicorn 进程。exe 控制台关闭/信号同样
  触发清理。
- **安全**：仅绑定 127.0.0.1；无鉴权（本地单用户，与桌面版一致）；密码只在
  内存；日志不回显密码。

## 7. API 契约（前后端约定，冻结）

统一返回：`{"ok": bool, "data": ..., "error": {"stage"?, "message"}}`；
慢操作返回 `{"job_id"}`，`GET /api/jobs/{id}` → `{state: queued|running|done|
error|cancelled, result?, error?, progress?}`。

数据形状（与 `models.py` 一致）：
- RadioInfo `{name, band, channel, htmode, device_path, display_name}`
- ApInfo `{ssid, bssid, channel, signal, encryption, frequency, uci_encryption}`
- VifStatus `{index, radio_name, ssid, bssid, ip_address, state, macaddr, band}`
  （state ∈ online|offline|disconnect，由 assoclist+IP 判定，同桌面版）
- WiredClientStatus `{index, macaddr, vlan_id, ip_address, state}`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /api/connect | {host, username, password} → job（登录、取 radios、fan=auto、发现残留 VIF/有线、启动轮询） |
| POST | /api/disconnect | 停轮询、清空会话视图（不清设备，同桌面版） |
| GET | /api/state | {connected, host, username, radios, max_stas, vif_indices, locks{vif,wired,lan_ip}, poll intervals, captures} |
| GET | /api/system/info | {board, info, temperatures, fan, lan_ip} |
| POST | /api/system/fan | {mode: auto\|on\|off} |
| POST | /api/system/lan-ip | {ip} → job（写 UCI→reload+dnsmasq→probe 重连；error.stage=write\|reconnect） |
| POST | /api/system/packages | multipart .apk 文件（网页选择文件，等价桌面选目录）→ job 上传+安装 |
| GET | /api/scan?radio= | 扫描 → job，result: ApInfo[] |
| POST | /api/vifs | {radio_name, ssid, bssid, encryption, key, count} → job（批量创建+等关联/DHCP） |
| POST | /api/vifs/delete | {indices: []} 或 {all: true} → job |
| POST | /api/vifs/reconnect | {indices: []} → job |
| POST | /api/vifs/refresh | 重新发现残留 VIF，返回 {vif_indices} |
| GET | /api/vifs/status | 轮询缓存：VifStatus[]（含 band/状态富化） |
| POST | /api/wired | {count, vlan_id?} → job（wan 抑制+逐个创建+等 DHCP） |
| POST | /api/wired/delete | {indices: []} 或 {all: true} → job（删后无残留还原 wan） |
| POST | /api/wired/refresh | 发现+返回 WiredClientStatus[] |
| GET | /api/wired/status | 轮询缓存：WiredClientStatus[] |
| POST | /api/poll/interval | {target: vif\|wired, seconds} |
| POST | /api/capture/start | {save_dir, bands: {"2g": {channel, bandwidth}?, "5g": {...}?}} → per-iface 捕获流 |
| POST | /api/capture/stop | {iface} 或 {all: true} |
| GET | /api/capture/status | [{iface, state, channel, packets, size_bytes}] |
| GET | /api/events | SSE：`log`（{level, key?, params?, text?, ts}）、`state`、`job`、`capture-stats`、`vifs`、`wired` |
| POST | /api/shutdown | 退出清理（closeEvent 语义）→ 关服 |
| GET | /api/i18n | 翻译表（en/zh，供前端初始化，key 与现有 `i18n.py` 一致） |

并发语义（与桌面版一致）：`locks.vif` 期间拒绝扫描/创建/删除/重连（busy 日志
WARN）；`locks.lan_ip` 期间拒绝所有设备操作；抓包进行中禁止 LAN IP 变更。

## 8. 目录结构

```
src/bpi_vif_manager/          # 核心模块保持不动
src/bpi_vif_manager/webapp/   # 新增：FastAPI 后端（app/session/jobs/events/routes）
webui/                        # 新增：React+TS+AntD 前端源码（Vite 构建 → webapp/static/）
packaging/                    # 新增：PyInstaller spec + 构建脚本 + 启动入口
tests/                        # 既有测试 + 新增 webapp 测试（不依赖 Qt）
```

## 9. 交给实现者的余量

- AntD 主题色/暗色：默认浅色现代风，暗色可后续加（不阻塞验收）
- APK 安装改为网页文件多选（无目录选择器），语义等价
- exe 默认端口 8765，被占用自动递增；`--port/--no-browser` 命令行开关
- 测试覆盖：会话状态机（锁/上限/清理/状态富化）+ 路由 + i18n 完整性
