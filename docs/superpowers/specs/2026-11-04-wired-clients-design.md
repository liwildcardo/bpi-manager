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
- 永久性改动：`network.wan` 的停用是运行期的，清理时必须恢复

## 3. 约束（真机实测）

- WAN 口 = eth1，`network.wan`（proto dhcp）默认占用它。虚拟客户端运行期间必须停用 wan，否则路由器会多看到一个"莫名客户端"，untagged 流量也会被它抢。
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

命名与无线侧 `vif_N` / `vifN_net` 对齐（`wcl_N` / `wclN_net`）。写入用 ubus UCI（`UbusClient.uci_set/uci_commit`），生效用现有 SSH 通道 `network reload`（沿用 LAN IP 功能验证过的 detach 组合命令模式）。

### 5.2 WAN 口运行期停用

- 创建第一个客户端时：停用 `network.wan`（netifd `option auto '0'`，实现时验证该字段名），commit + reload。
- 删除最后一个客户端 / 退出清理时：恢复 `auto '1'` 并重启 wan。
- `wan6` 同步处理（同为 eth1）。

### 5.3 状态推导

- 每客户端：`network.interface.dump` 中 `wclN_net` 的 up + IP → 三态（online / offline / disconnect）。
- 复用现有 `WirelessManager.get_interface_statuses` 的解析模式；新增 `WiredManager.get_client_statuses() -> list[WiredClientStatus]`。
- 刷新机制复用现有模式：轮询线程 + 事件唤醒（`StatusPollWorker.wake()` 同款），间隔可设置。

### 5.4 GUI

- 新面板 `gui/wired_panel.py`：创建区（数量 spinbox 1–32、VLAN ID 可选输入（1–4094）、创建按钮、全部删除）+ 客户端表（MAC / VLAN / IP / 状态 + 删除选中）+ 刷新按钮。
- 标签页插在「虚拟无线客户端」之后、「业务仿真」之前。
- i18n 全部新键 zh/en 齐全。
- 守卫：LAN IP 修改进行中拒绝创建/删除；无线侧操作互不阻塞（不同设备端资源）。
- 面板内容外层 QScrollArea（沿用系统信息页的防压缩处理）。

### 5.5 Worker 与生命周期

- `CreateWiredClientsWorker`（QThread）：逐个写 UCI → commit → reload → 等待 DHCP（每客户端超时 30s，同无线创建节奏）→ 逐条日志。
- `DeleteWiredClientsWorker`：删除对应 UCI 三段（zone/interface/device）+ VLAN 设备按引用计数回收 + commit + reload。
- 退出清理：closeEvent 清理全部 wired 客户端并恢复 wan（复用现有 `_CleanupWorker` 模式与"LAN 变更中跳过清理"的既有判定）。

## 6. 测试

- `WiredManager` UCI 写入/删除序列（mock client，断言 schema 逐字段）——含 VLAN 设备复用与回收
- 状态推导三态（mock dump 数据）
- 校验：VLAN ID 1–4094、数量 1–32、非法输入拒绝
- GUI 面板信号、守卫拒绝路径
- 真机手动：路由器 DHCP 租约列表看到 N 个客户端（不同 MAC）；VLAN 分流需交换机环境另验

## 7. 留给实现者

1. **实现第一步 = 受控 schema 尖刺**：在真机一次性写入 §5.1 测试配置 → `network reload` → 验证 `wclN`/`eth1.<vid>` 链路对象生成（MAC/mode 正确）→ 立即回滚。若 netifd 字段名与文档有出入（`macaddr`/`mode`/8021q 的 `vid` 等），以真机为准修订本文档对应行。
2. wan 停用字段验证（`auto '0'` vs `disabled '1'`），选真机有效的那个。
3. 尖刺与 reload 必须走 detach 组合命令（LAN IP 功能教训：reload 断连会杀掉链式命令）。
4. 数量上限 32 为 UI 防呆值；内核可承受更多，不做硬限制。
