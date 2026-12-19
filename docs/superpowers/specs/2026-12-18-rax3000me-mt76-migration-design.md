# RAX3000Me 开源无线驱动迁移设计（mtwifi → mt76）

- **日期**: 2026-12-18
- **状态**: 已执行（2026-12-19）：结论见 [验证报告](2026-12-19-rax3000me-mt76-validation-report.md)
- **前序文档**: [2026-12-18-rax3000me-reuse-research.md](2026-12-18-rax3000me-reuse-research.md)（mtwifi 调研存档，含"每频段 1 STA"三级证据）
- **固件目标（用户已确认）**: **ImmortalWrt 25.12.2 官方 mt76 版**（cmcc_rax3000me）

---

## 1. 背景与意图

RouterLab 需要低成本的标准客户端模拟节点。BPI-VIF-Manager 工具的多 STA 能力依赖 mac80211/mt76 驱动栈。样机 CMCC RAX3000Me 当前刷的 ImmortalWrt 24.10-SNAPSHOT 使用 MTK 私有 mtwifi 驱动，配置层硬限制每频段 1 个 STA（已三级证据确凿，见前序存档）。经验证：**限制来自固件驱动栈而非硬件** —— 官方 ImmortalWrt 对该设备提供 mt76 驱动，mt76 源码声明 `station <= 19`/radio。本设计规划一次受控的固件迁移，恢复该设备的多 STA 能力。

**用户决策记录**：① 选 ImmortalWrt 25.12.2（而非 OpenWrt 24.10.8 —— 避免 opkg 断掉工具的 apk 装包路径；与 BPI 目标固件同家族同代）；② 第一阶段只做信息采集与兼容性分析，**未经确认不执行刷机、不擦除分区、不改 Bootloader**；③ 不再对 mtwifi 私有驱动做适配开发；④ 2026-12-18 验收瘦身——**第一轮只回答"多 STA 是否有效"（三判定点）**，打流、稳定性、工具端到端与代码适配全部移至第二轮（有效后另行立项）。

## 2. 目标 / 非目标 / 反目标

**目标（第一轮：回答"多 STA 是否有效"）**
1. 样机刷入 ImmortalWrt 25.12.2（cmcc_rax3000me，mt76/mac80211）
2. **判定点①** 驱动声明：`iw phy phy0/phy1 info` 出现 `#{ managed } <= 19`、双 radio 齐备
3. **判定点②** 上限实测：单频段批量建 STA 至失败为止，每个须关联成功 + 独立 IP，**记录实际上限 N**（建 VIF 用一次性 shell 测试脚本，非产品代码）
4. **判定点③** 双频并发：2.4G + 5G 同时各挂一批，确认资源不互斥

**第二轮（仅第一轮判定"有效"后启动，另行立项）**
- TCP/UDP 打流、24 小时稳定性、BPI-VIF-Manager 端到端与代码适配；第一轮唯一交付物 = 有效性结论 + 实际上限数字

**非目标**
- 不修改 mtwifi 私有驱动（方案 C，已否决）
- 不做 eMMC 版 GPT/BL2 手术（本机是 NAND 版）
- 不写入 factory 分区（无线校准数据）
- 不使用 `sysupgrade -F` 绕过兼容性检查
- 不保留当前系统配置（`-n`：驱动栈切换，按官方建议不保留）
- 不做 BPI-VIF-Manager 的代码级修复（风扇面板、SSH 密码支持等）——延续"暂停适配开发"决策；本计划交付 = 刷机 + **多 STA 有效性结论**（复用评估与工具侧待修项在第二轮报告中给出）

**反目标（出现即视为失败）**
- 变砖：必须全程保住 U-Boot web 救援通道
- 丢失 factory 校准数据
- 刷后 `managed < 19`：验收不通过则停止投入、回报重新评估

## 3. 约束

| 约束 | 影响 |
|------|------|
| NAND 版（无 mmcblk，overlay 在 ubi0_3） | 走官方 NAND 三步流程，无需 GPT 手术 |
| 未接串口，U-Boot web 是唯一救援通道 | 救援操作（RESET+通电）需人工在场 —— **用户已确认刷机全程在场** |
| 路由器无外网（DNS 不通） | 镜像在 PC 下载，经 SSH 上传到 /tmp |
| PC 与路由器有线直连 | 刷机窗口不依赖 WiFi |
| 刷后 LAN IP 192.168.6.1 → 官方默认 192.168.1.1 | PC 网络改 DHCP；工具连接地址改输 |
| 单信道约束 `#channels <= 1`（mt76 源码确认） | 与 BPI 相同，属预期而非缺陷 |
| 样机 DDR3/DDR4 型号未定 | 仅影响方案 B（见 §8 风险 R1） |

## 4. 已确认事实（一手证据）

### 4.1 分区与布局兼容性 ✅

| 当前 `/proc/mtd` | 官方 NAND DTS（dtso） | 结论 |
|---|---|---|
| mtd4 bl2 0x100000 | `bl2 @0x0 0x100000` | 一致 |
| mtd3 u-boot-env 0x80000（全 0xFF，空） | `u-boot-env @0x100000 0x80000` | 一致（实际 env 在 UBI 卷） |
| mtd2 factory 0x200000 | `factory @0x180000 0x200000` | 一致（只读，备份） |
| mtd1 fip 0x200000 | `fip @0x380000 0x200000` | 一致 |
| mtd0 ubi 0x7200000 | ubi 余下全部 + NMBM 保留 | 一致 |

- UBI 卷：`ubootenv / ubootenv2 / fit / rootfs_data` —— 与官方 mediatek/filogic 布局一致（官方 u-boot-envtools 同样使用 ubootenv/ubootenv2）
- 当前 cmdline `root=/dev/fit0 rootwait` 与官方 DTS `bootargs-override` **逐字相同**
- 当前 U-Boot（FIP 内）为现代 U-Boot（bootmeth/bootmgr/UBI/bootm/FIT 齐备），env 分区为空 → 用编译默认 env + UBI env 卷

### 4.2 mt76 多 STA 声明 ✅（源码级）

`drivers/net/wireless/mediatek/mt76/mt7915/{mt7915.h,init.c}`（MT7981 与 BPI 的 MT7986 共用此驱动）：
```c
#define MT7915_MAX_INTERFACES 19
if_limits:  station <= 19,  AP <= 16,  adhoc <= 1
if_comb:    max_interfaces = 19,  num_different_channels = 1
```

**注意（builder check 指出）**：`max_interfaces = 19` 是**总接口数**上限，AP 与 STA 共享额度 —— 19 STA + 1 AP = 20 > 19 会被拒。因此"每频段 19 STA"只能在该 radio 自身 AP 关闭的基准工况下达成；AP 开启时上限为 18 STA + 1 AP。验收按两种工况分别测量（§10）。

### 4.3 官方镜像清单（ImmortalWrt 25.12.2，sha256 已核对源）

| 文件 | sha256（前16位） | 用途 |
|---|---|---|
| `...-cmcc_rax3000me-squashfs-sysupgrade.itb` | `f67dda65ace04482…` | 方案 A/B 主镜像 |
| `...-cmcc_rax3000me-initramfs-recovery.itb` | `124f5493fe65dd17…` | 救援（RAM 启动） |
| `...-cmcc_rax3000me-nand-ddr3-preloader.bin` | `eddeed1d4127130f…` | 方案 B（DDR3） |
| `...-cmcc_rax3000me-nand-ddr3-bl31-uboot.fip` | `6ed1033f9d8783ef…` | 方案 B（DDR3） |
| `...-cmcc_rax3000me-nand-ddr4-preloader.bin` | `68c39de12f01159a…` | 方案 B（DDR4） |
| `...-cmcc_rax3000me-nand-ddr4-bl31-uboot.fip` | `0e4f4d409473c8aa…` | 方案 B（DDR4） |

注意：官方对 rax3000m 与 rax3000me 是**分开的设备定义**（sysupgrade 哈希不同），本机 board_name=`cmcc,rax3000me`，用 rax3000me 专属镜像，兼容性最干净。

### 4.4 兼容性预检 ✅（2026-12-18 实测）

- 六个镜像 PC 侧 sha256 与官方 `sha256sums` 逐一比对**全部一致**
- 镜像上传路由器 `/tmp` 后远端 sha256 复核一致（17,826,070 字节）
- `sysupgrade -T /tmp/sysupgrade.itb` → **EXIT=0，兼容性预检通过**（板型 `cmcc,rax3000me` 与镜像元数据匹配）
- 当前 BL2/FIP **不是**官方文件（sha256 比对不匹配任何官方变体）→ 方案 B 需要重写引导

### 4.5 备份清单 ✅（存放于 `firmware/backup-rax3000me/`）

| 文件 | 字节 | sha256（前16位） | 说明 |
|---|---|---|---|
| `mtd4-bl2.bin` | 1,048,576 | `8dfa5bd550da5ac9` | 当前 BL2（含 DDR3+DDR4 双字符串，疑似通用件） |
| `mtd1-fip.bin` | 2,097,152 | `b7c99dc1b1df3c39` | 当前 U-Boot |
| `mtd2-factory.bin` | 2,097,152 | `9448f4b228560dc9` | **无线校准数据（永不写入）** |
| `mtd3-uboot-env.bin` | 524,288 | `043e238a765f7cfb` | 全 0xFF（空） |
| `mtd0-fit-volume.bin` | 61,202,432 | `223061a4878154c8` | **当前可启动系统镜像（FIT，回滚用）** |

## 5. 方案对比（Approaches）

| | **方案 A：直接 sysupgrade**（选定，先行） | 方案 B：官方引导 + sysupgrade | 方案 C：改 mtwifi 私有驱动 |
|---|---|---|---|
| 步骤 | 备份 → `-T` 预检 → `sysupgrade -n`（**不碰 BL2/FIP**） | `mtd write` 官方 preloader → `mtd write` 官方 FIP → `sysupgrade -n` | 改 mtwifi_cfg/netifd 脚本/驱动参数 |
| 风险 | **低**：引导原封不动；启动失败自动进 U-Boot web，可救援/回滚 | **高**：DDR3/DDR4 选错 = BL2 初始化失败 = 硬砖（web 救援也起不来） | 高工作量；驱动底层资源限制未知（前序调研已判不可行） |
| 前置条件 | 无 | ① 判定本机 DDR 型号 ② 确认 U-Boot web 能刷 BL2/FIP | — |
| 依据 | 分区/卷/cmdline 全部与官方一致（§4.1），当前 U-Boot 支持 UBI+FIT+bootm | 官方 PR #13513 标准流程 | 前序存档三级证据 |

**固件版本选择（已定）**：ImmortalWrt 25.12.2 —— apk 包管理使 BPI 工具的 `apk add` 装包路径与 `firmware/*.apk` 直接复活（同代同架构 aarch64_cortex-a53），且与 BPI 目标固件同家族，ubus 行为一致。OpenWrt 24.10.8 为 opkg（工具装包功能需二次适配），OpenWrt 25.12.5 可行但发行版家族与 BPI 不同。

**决策规则**：A 先行。A 启动失败 → 救援通道（§7）→ 评估是否转 B；转 B 必须先完成 DDR 判定与 U-Boot web 刷写能力确认，否则不碰引导。

## 6. 执行阶段（设计级；命令级细节留给实现计划）

- **P1 信息采集与兼容性分析**（只读，大部分已完成）
  - ✅ 分区/卷/cmdline/驱动/mt76 源码/镜像清单/五项备份
  - ✅ 镜像 sha256 核对（PC 侧 + 路由器侧双重复核）；`sysupgrade -T` EXIT=0
- **P2 救援通道预验证**（**需人工在场；用户已确认全程在场**，在动 sysupgrade 之前）
  - 按样机说明（附录 A）进 U-Boot web：盘点页面能力——能否单独刷 BL2/FIP？是否显示 DDR 型号/内存信息？确认救援通道确实可用后再执行 P3
- **P3 刷机（方案 A）**
  - 上传镜像到 `/tmp` → sha256 核对 → `sysupgrade -T` → **用户现场 go/no-go 放行** → `sysupgrade -n` → 观察启动 → PC 改 DHCP，以 192.168.1.1 接入
- **P4 驱动验证**
  - `lsmod | grep -E 'mt76|mac80211'`、`iw dev`（应现 phy0/phy1 + wlan）、`iw phy phy0/phy1 info | grep -A15 'valid interface combinations'`
- **P5 多 STA 有效性验证（瘦身版，判定点②③）**
  - 上游 AP：**TP-Link_579A**（密码 `56437973`，用户 2026-12-18 指定）；P5 前先核实其 DHCP 池 ≥19/频段与最大关联数，不足则调池或换 AP
  - 判定点②：单频段用一次性 shell 测试脚本（uci batch 循环，不进产品代码）批量建 STA 至失败为止，逐个确认关联 + 独立 IP，记录实际上限
  - 判定点③：双频同时各挂一批，确认互斥性
  - 打流、24h 稳定性、工具端到端 → 移至第二轮
- **P6 工具复用评估（移至第二轮）**
  - BPI-VIF-Manager 连接样机实测：连接、扫描、建 VIF、删 VIF、抓包、装包 —— 仅第一轮判定有效后启动

**失败分支**：P3 启动失败 → U-Boot web 刷 `initramfs-recovery.itb`（RAM 启动）→ 从恢复环境重刷 sysupgrade；若确认当前 U-Boot 无法启动官方 FIT → 转方案 B（先完成 DDR 判定 + web 刷引导能力确认）；web 亦可重刷 §4.5 的 fit 卷备份回滚当前系统。

## 7. 备份与救砖方案

- **已完成**：§4.5 五项备份（PC 侧 `firmware/backup-rax3000me/`），含 factory 校准与当前可启动系统
- **救援通道**（样机说明，附录 A 转录）：牙签按住 RESET 不放 → 通电 → 约 10 秒松开 → PC 浏览器 `192.168.1.1`（U-Boot 自带 DHCP）→ 上传固件 → Update → 重启 → PC 改回自动获取，用新网关进管理后台。说明照片称"系统出错会自动进入 U-Boot"
- **铁律**：不写 factory；不用 `-F`；引导分区（bl2/fip）仅在方案 B 且完成 DDR 判定后写入

## 8. 风险清单

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R1 | DDR3/DDR4 型号不明（官方 rax3000me 分两种引导） | 方案 B 选错 = 硬砖 | A 路径完全不碰引导；B 前必须判定（P2 的 U-Boot web 信息页 / 向样机提供方确认 / BL2 内含双串疑为通用件需验证） |
| R2 | `sysupgrade -T` 板型不兼容 | A 路径受阻 | `-T` 先行；rax3000me 专属镜像已选；不 `-F`，转 B |
| R3 | 当前 U-Boot 无法启动官方 FIT | A 失败 | P2 先验证救援；web 可刷 recovery.itb 或回滚 fit 卷备份 |
| R4 | 刷机窗口断电/断网 | 系统损坏 | 有线直连、窗口期操作、勿断电；兜底同 R3 |
| R5 | 刷后 IP 变更误判失败 | 误操作 | 预先约定：刷后 DHCP、网关 192.168.1.1 |
| R6 | 实测 `managed < 19` 或 STA 上不去 | 核心目标落空 | 验收不过即停止投入并回报；可对比 24.10.8 版本排查（不作为默认路径） |

## 9. 刷机后 BPI-VIF-Manager 复用评估预期（评估执行移至第二轮）

| mtwifi 时期的适配项（前序存档 §6） | 刷 mt76 后 |
|---|---|
| 1. `rc init wireless restart` 失败 | ✅ 消失（官方有 /etc/init.d/wireless） |
| 2. `_get_phy_name` radioN→phyN 失效 | ✅ 消失（恢复标准 radio0/radio1/phy0/phy1） |
| 3. `channel='auto'` 崩溃 | ✅ 消失（官方配置 channel 为数值） |
| 4. `iw list` 不可用 / max_stas 恒 19 错误 | ✅ 消失（`iw list` 可用且 19 为真值） |
| 5. opkg vs apk 装包失败 | ✅ 消失（25.12 = apk，捆绑 .apk 同代同架构可用） |
| 6. 风扇面板误显示（has_fan_hardware 忽略退出码） | ⚠️ 仍在（代码 bug；**不在本计划范围**，评估报告列为待修项） |
| 7. SSH 公钥未装（ssh_utils 无密码登录） | ⚠️ 仍在（`-n` 后配置清空；**设备侧装公钥纳入 P6 前置步骤**，工具侧密码支持不在本计划范围） |
| 8. i18n 硬编码 phy0/phy1 标签 | ✅ 恰好正确 |
| 9. 扫描结果无 frequency 字段 | ⚠️ 视 mt76 iwinfo 输出而定（待 P4 实测） |

## 10. 验收标准

**第一轮（本计划）—— 三判定点全过 = "多 STA 有效"**

1. 判定点①：`iw phy phy0/phy1 info` 均声明 `#{ managed } <= 19`、`#channels <= 1`（预期，与 BPI 一致）
2. 判定点②：单频段实测建到失败为止——每个成功 STA 均有关联 + 独立 IP；**记录实际上限 N**（预期：基准工况 19 / AP 共存 18+1）
3. 判定点③：双频同时在线无资源互斥（合计目标 36~38）
4. 结论输出：**有效/无效 + 实际上限数字 + 阻塞点（若有）**

**第二轮（另行立项，仅第一轮有效后）**

- TCP/UDP 打流阈值、24 小时稳定性、BPI-VIF-Manager 端到端（连接 → 扫描 → 建 VIF → 关联 → 删除 → 抓包 → 装包）

## 11. 留给实现计划的内容

- 各阶段精确命令序列与每步回滚命令
- 一次性 STA 批量测试脚本（uci batch 循环）的写法与"建到失败"判定逻辑
- 上游 AP 容量核实的执行细节（已确认 AP 为 TP-Link_579A，见 §6 P5）
- 验收失败时的分诊流程（R6）
- 第二轮立项范围备忘：打流端拓扑（PC 网卡在 192.168.199.0/24，若 TP-Link LAN 即该网段则 PC 直接作打流端）、稳定性、工具端到端

## 附录 A：样机 U-Boot 操作说明（用户提供的照片转录）

> 路由器管理后台 IP：192.168.6.1；用户名 root / 密码 password；WiFi 名称 immortalwrt（未设置密码）
>
> 进 uboot 后台教程：这个 uboot 带 DHCP 的不用固定 IP，用网线一端插在路由器 Lan 口上，另一端连接电脑网口。用牙签或者卡针等插住 RESET 键不要松开，然后再给路由器通电。过个 10 秒钟左右松开 RESET 键，在电脑上打开浏览器输入 192.168.1.1 就可以进入 UBOOT 后台，选择对应的固件文件上传点 update，等待路由器重启后，把网络改回自动获取，用新的网关地址进入路由器管理后台。

## 附录 B：关键哈希

- 官方镜像哈希：见 §4.3（完整值见 `downloads.immortalwrt.org/releases/25.12.2/targets/mediatek/filogic/sha256sums`）
- 本地备份哈希：见 §4.5
- 官方分区 DTS：`target/linux/mediatek/dts/mt7981b-cmcc-rax3000m-nand.dtso`（rax3000me 同布局）
- mt76 源码：`drivers/net/wireless/mediatek/mt76/mt7915/{mt7915.h,init.c}`
- 官方支持依据：[openwrt/openwrt#13513](https://github.com/openwrt/openwrt/pull/13513)
