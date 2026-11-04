# 虚拟有线客户端 设计文档

日期：2026-11-04
状态：待批准

## 1. 意图与背景

用 BPi 空闲的 WAN 口（eth1）批量模拟**真实的有线终端**：每个虚拟有线客户端有独立 MAC、自行 DHCP 获取地址，路由器把它当作一台正常有线客户端；每个客户端可标注 VLAN，当 WAN 口接入交换机 trunk 时，不同 VLAN 的客户端可归属到不同路由器——一根线模拟"多路由器下的有线接入"场景。与虚拟无线客户端互补，构成完整的多客户端接入测试能力。

GUI 新增标签页「虚拟有线客户端」，插在「虚拟无线客户端」与「业务仿真」之间。**业务仿真模块本次不接入**（该模块后续大改，届时再评估接线客户端）。

## 2. 目标 / 非目标 / 反目标

**目标**
- 批量创建/删除虚拟有线客户端；每客户端独立 MAC + DHCP，被路由器正常识别、具备正常有线能力
- 每客户端可选 VLAN ID（留空 = untagged 直连）；多客户端可共用同一 VLAN
- 状态监控：MAC / VLAN / IP / 三态状态（online = 有 IP，offline = 链路 up 无 IP，disconnect = 无载波）
- 客户端间隔离（防火墙 zone，与虚拟无线客户端同等强度）
- 退出自动清理；重启 BPi 后配置不残留（与无线 VIF 同一语义：退出清理）

**非目标**
- 不接入业务仿真模块（后续大改另议）
- 不做 netns 隔离（原厂固件无工具，见方案对比）
- 不做路由/NAT：客户端流量直达路由器，BPi 只是"多台终端"
- 不修改子网掩码、DHCP 池等路由器侧/设备侧既有配置

**反目标**
- 改变 BPi 的**系统固件**（刷机、内核/根文件系统固化修改）：绝对禁止。
- **不可复原的修改**：工具对设备端的任何修改（含既有配置如 `network.wan` 的临时变更）都必须记录并**完整复原**——退出清理执行复原；异常退出/重启后由下次连接自愈复原。"非侵入式"的定义（用户澄清）：①不改变系统固件；②工具下发的修改可复原。apk 安装为显式例外。
- 除复原所需的信息外遗留任何痕迹。

## 3. 约束（真机实测）

- WAN 口 = eth1，`network.wan`（proto dhcp）默认占用它。虚拟客户端运行期间**禁用 wan**（可复原，见 §5.2），确保路由器只看到虚拟客户端本体。
- 应用机制：ubus UCI 写入（新增节）+ `network reload`（netifd 增量下发，只应用新增对象，是"新增性生效"而非修改既有服务；无线 VIF 同款语义）。
- **原厂固件 netns 不可用**：BusyBox ip 是精简版（无 `ip netns`），`unshare`/`nsenter` 均不存在（已实测）。
- macvlan 与 8021q VLAN 子接口**原厂可直接创建**（`ip link add type macvlan/vlan` 实测成功）；udhcpc 在位。
- 运行态对象（macvlan/VLAN 链路）重启自动消失；UCI 配置按无线 VIF 同样方式管理（退出清理）。
- netifd 的 UCI macvlan/8021q 配置字段需在实现第一步用受控尖刺验证（见 §7）。

## 4. 备选方案

| 方案 | 描述 | 取舍 |
|------|------|------|
| A. netns + macvlan | 每客户端独立网络栈，隔离最强 | 原厂无 netns 工具，需给 BPi 装包（打破反目标）；生命周期自管复杂度高 |
| B. UCI 网络接口 + 防火墙 zone（**选定**） | macvlan 交给 netifd（proto dhcp），防火墙 zone 隔离——与虚拟无线客户端完全同构 | 零新依赖、零安装；隔离强度与无线侧一致（弱于 netns，但满足目标）；路由器侧体验与 A 无差别 |

选 B。理由：硬性目标（路由器正常识别 + 正常有线能力 + VLAN 分流）B 全部满足且架构已被无线侧证明；A 的净增益仅为更强隔离，代价是装包与自管 netns。业务仿真将来大改时若走 netns 路线，本页接口（创建/删除/状态）不变，底层可换装。

## 5. 实现设计

### 5.1 设备端 UCI schema（每个客户端 N = 0,1,2...）

```
config device 'wclN_dev'
    option name 'wclN'          # netdev 名
    option type 'macvlan'
    option ifname 'eth1'        # VLAN 模式为 'eth1.<vid>'
    option mode 'private'       # macvlan 间 L2 隔离（流量仍正常出线）
    option macaddr '02:xx:xx:xx:xx:xx'   # 随机本地管理地址（与无线同风格）

config interface 'wclN_net'
    option proto 'dhcp'
    option device 'wclN'

config zone 'wclN_zone'
    option name 'wclN'
    option network 'wclN_net'
    option input 'REJECT'
    option output 'ACCEPT'
    option forward 'REJECT'
```

VLAN 设备（每个 VID 一个，同 VID 的客户端复用）：

```
config device 'eth1_<vid>'
    option name 'eth1.<vid>'
    option type '8021q'
    option ifname 'eth1'
    option vid '<vid>'
```

命名与无线侧 `vif_N` / `vifN_net` 对齐（`wcl_N` / `wclN_net`）。写入用 ubus UCI（`UbusClient.uci_set/uci_commit`），生效走 `network reload`（见 §3 应用机制说明）。

### 5.2 WAN 口抑制（可复原）

路由器不应看到 BPi 自己作为额外客户端（用户确认该杂音不可接受）。做法——创建第一个客户端时禁用 `network.wan`/`wan6` 中**当前启用**的接口，并写入**标记节**逐接口记录"由本工具禁用、原状态为启用"：

```
config wcl_meta 'meta'
    option wan_disabled_by_tool '1'
    option wan6_disabled_by_tool '1'
```

- 标记为**逐接口触碰标记**：`wan_disabled_by_tool` / `wan6_disabled_by_tool` 各自**仅当**该接口原为启用、且由本工具禁用时才写入（示例中两个标记并存仅当两个接口都被本工具禁用）。
- **逐接口判断**：只在该接口当前为启用时禁用并打对应标记；若用户本来就禁用了该接口（或该接口不存在），不碰、不记。wan 与 wan6 相互独立。
- 禁用 = UCI 置 `disabled '1'`（字段名以实现时真机验证为准，见 §7）+ 立即 `ifdown`，保证 `network reload` 不会复活它。
- **复原时机**：删除最后一个客户端、退出清理、或下次连接发现无残留 `wcl_*` 而标记存在（异常退出/重启后的自愈）。
- **复原动作**：仅将标记节中**被标记**的接口（`wan_disabled_by_tool` / `wan6_disabled_by_tool`）恢复启用，用户自禁的接口保持原状；然后删除标记节。
- 重启一致性：`wcl_*` 为持久 UCI（与无线同语义），重启后"wcl_* 在 → wan 禁用保持"，状态自洽；无残留则自愈还原。

### 5.3 状态推导

- 三态真相来自**两个已真机验证的只读来源**：
  - **载波**：`network.device status {"name": "wclN"}` → `carrier` 字段（ubus-rpc 可查，已实测；macvlan 载波跟随底层 eth1，拔线时全部客户端正确显示 disconnect；设备不存在也视为 disconnect）。
  - **IP**：`network.interface.dump` 中 `wclN_net` 的 ipv4-address。
- 映射：`carrier=false` → disconnect；`carrier=true` 且有 IP → online；`carrier=true` 无 IP → offline。
- 注意：`network.interface.dump` 的 `up` 对 `proto dhcp` 表示"协议 up（已获租约）"，**不能单独作为三态依据**（builder check 指出的缺口，由上述双源补齐）。
- 刷新机制复用现有模式：轮询线程 + 事件唤醒（`StatusPollWorker.wake()` 同款），间隔可设置。
- 接口：`WiredManager.get_client_statuses() -> list[WiredClientStatus]`（含 MAC/VLAN/IP/state）。

### 5.4 GUI

- 新面板 `gui/wired_panel.py`：创建区（数量输入——**不设人为上限，可创建数量由硬件/内核实际能力决定**，逐个创建、失败逐条报告；输入框范围仅为控件技术边界，不是硬件上限的声明、与无线客户端的硬件限制无关；VLAN ID 可选输入（1–4094）、创建按钮、全部删除）+ 客户端表（MAC / VLAN / IP / 状态 + 删除选中）+ 刷新按钮。
- 标签页插在「虚拟无线客户端」之后、「业务仿真」之前。
- i18n 全部新键 zh/en 齐全。
- 守卫：LAN IP 修改进行中拒绝创建/删除；无线侧操作互不阻塞（不同设备端资源）。
- 面板内容外层 QScrollArea（沿用系统信息页的防压缩处理）。

### 5.5 Worker 与生命周期

- `CreateWiredClientsWorker`（QThread）：逐个写 UCI → commit → reload → 等待 DHCP（每客户端超时 30s，同无线创建节奏）→ 逐条日志；设备端拒绝（内核/netifd 报错）如实报告该条失败。
- `DeleteWiredClientsWorker`：删除对应 UCI 三段（zone/interface/device）+ VLAN 设备按引用计数回收 + commit + reload。
- 退出清理：closeEvent 清理全部 wired 客户端，并按 §5.2 标记节逐接口复原（仅恢复被标记的接口）、删除标记（复用现有 `_CleanupWorker` 模式与"LAN 变更中跳过清理"的既有判定）。

## 6. 测试

- `WiredManager` UCI 写入/删除序列（mock client，断言 schema 逐字段）——含 VLAN 设备复用与回收
- 状态推导三态（mock 双源数据：`network.device` 的 carrier + `network.interface` dump 的 IP）
- 校验：VLAN ID 1–4094、数量为正整数、非法输入拒绝；创建失败逐条报告的路径
- GUI 面板信号、守卫拒绝路径
- 真机手动：路由器 DHCP 租约列表看到 N 个客户端（不同 MAC）；VLAN 分流需交换机环境另验

## 7. 留给实现者

1. **netifd 字段验证改为只读方式**：不做设备端配置尖刺（不写试验配置）。以 OpenWrt/netifd 官方文档与源码为准核对 §5.1 字段（macvlan 的 `mode`/`macaddr`、8021q 的 `vid`）；真实验证就是**首次创建**本身——创建是新增性写入，schema 若有出入会当场报错并由清理流程回滚，不留残留。
2. **非侵入原则的执行标准**：不改系统固件；任何下发的修改（含 wan 禁用）都携带并实际执行复原路径（正常退出复原 + 异常后连接自愈）。wan 禁用字段（`disabled '1'` vs `auto '0'`）与标记节机制按只读文档核对，首次创建即真实验证。
3. **数量上限不由工具规定**：可创建的虚拟有线客户端数量由硬件/内核实际能力决定（与无线侧每 radio 19 个的硬件限制无关）。创建流程逐个执行，设备端拒绝时在创建日志中如实报告该条失败并继续/停止（按失败性质）；UI 不宣称任何"最大数量"。
