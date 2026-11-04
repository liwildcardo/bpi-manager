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
- 给 BPi 安装任何软件包（方案 B 的核心动机之一，工具保持"轻、不改设备"）
- **修改设备既有配置或服务**——`network.wan`/`wan6`、系统服务、既有接口一律不动。工具只允许**新增且可回收**的对象（UCI 配置节、链路对象、防火墙 zone），退出清理、不留痕迹。仅有的例外：用户显式点名的修改（如 LAN IP 功能）与必要的 apk 安装。

## 3. 约束（真机实测）

- WAN 口 = eth1，`network.wan`（proto dhcp）默认占用它。**按不干预原则保持原样**：路由器会多看到 BPi 自己这一个客户端（见 §5.2 副作用说明），虚拟客户端本身的识别不受影响。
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

### 5.2 WAN 口不干预原则

`network.wan`（eth1）**保持原样不动**（不 ifdown、不改 UCI）。已知可见副作用：虚拟客户端运行期间，路由器除了看到 N 个虚拟客户端，还会看到 BPi 自己（eth1 真实 MAC）作为第 N+1 个客户端获取 DHCP 地址。这不影响虚拟客户端被正常识别。若日后确认这第 N+1 个客户端干扰测试，再单独评估运行期 ifdown 方案（属设备状态改动，需用户明示授权）。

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
- 退出清理：closeEvent 清理全部 wired 客户端（复用现有 `_CleanupWorker` 模式与"LAN 变更中跳过清理"的既有判定）；wan 本就未动，无需恢复。

## 6. 测试

- `WiredManager` UCI 写入/删除序列（mock client，断言 schema 逐字段）——含 VLAN 设备复用与回收
- 状态推导三态（mock 双源数据：`network.device` 的 carrier + `network.interface` dump 的 IP）
- 校验：VLAN ID 1–4094、数量为正整数、非法输入拒绝；创建失败逐条报告的路径
- GUI 面板信号、守卫拒绝路径
- 真机手动：路由器 DHCP 租约列表看到 N 个客户端（不同 MAC）；VLAN 分流需交换机环境另验

## 7. 留给实现者

1. **netifd 字段验证改为只读方式**：不做设备端配置尖刺（不写试验配置）。以 OpenWrt/netifd 官方文档与源码为准核对 §5.1 字段（macvlan 的 `mode`/`macaddr`、8021q 的 `vid`）；真实验证就是**首次创建**本身——创建是新增性写入，schema 若有出入会当场报错并由清理流程回滚，不留残留。
2. 整个实现严格遵守 §2 反目标：除新增可回收对象外，不写、不改、不重启设备任何既有配置与服务。
3. **数量上限不由工具规定**：可创建的虚拟有线客户端数量由硬件/内核实际能力决定（与无线侧每 radio 19 个的硬件限制无关）。创建流程逐个执行，设备端拒绝时在创建日志中如实报告该条失败并继续/停止（按失败性质）；UI 不宣称任何"最大数量"。
