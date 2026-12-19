# RAX3000Me mt76 迁移验证报告（第一轮）—— BPI 工具重构依据

- **执行周期**: 2026-12-18 ~ 2026-12-19
- **设备**: CMCC RAX3000Me（NAND 版），LAN 192.168.6.1 → 迁移后 192.168.1.1
- **迁移前**: ImmortalWrt 24.10-SNAPSHOT（MTK 私有 mtwifi 驱动，每频段硬限 1 STA）
- **迁移后**: ImmortalWrt 25.12.2 r38135（kernel 6.12.103，**mt76/mac80211 开源驱动**）
- **相关文档**: [设计文档](2026-12-18-rax3000me-mt76-migration-design.md) · [实施计划](../plans/2026-12-18-rax3000me-mt76-migration.md) · [mtwifi 前序调研](2026-12-18-rax3000me-reuse-research.md)
- **测试工具**: `.recon/sta_bulk_test.sh`（批量 STA）、`.recon/ramp_sequential.sh`（逐个递增坡道）等，见附录 A

---

## 1. 执行摘要

**结论：多 STA 模拟有效性成立（驱动级 + 5G 实测口径；2.4G 关联计数与判定点③ 双频并发未测——spec §10 的"三判点全过"口径未满，其中判定点③ 已由用户指令豁免，见 §7）。** 迁移（方案 A 直接 sysupgrade）一次成功，固件/驱动层完整达成了 mtwifi 时代无法企及的能力；实际链路上限受测试用 AP（TP-Link 消费级路由）容量制约，而非路由器本身。

| 层级 | 实测结果 |
|------|----------|
| **驱动声明（判定点①）** | phy0、phy1 均声明 `#{ managed } <= 19`，`#channels <= 1` ✅ |
| **创建能力** | 单频段 **19/19** 虚拟 STA 同时创建，零驱动拒绝 ✅ |
| **RF 关联能力** | 并行 **19/19**（10dBm）、逐个递增 **18/18**，全部完成 WPA2 握手 ✅ |
| **完整链路（关联+独立 IP）** | 5G 峰值 **17**（逐个递增按规则停在第 18 个），稳态 **~15** ⚠️ |
| **瓶颈归属** | **全部在 AP 侧**（TP-Link 并发 DHCP 容量 ~17、高负载驱逐 ~15）；固件/驱动**从未拒绝**（无 ENOSPC） ✅ |
| **判定点③（双频并发）** | 未执行（用户暂停 2.4G 测试）⏸ |

**对比基线**：mtwifi 时代每频段硬限 **1 个** STA → 现在 5G 单频段完整链路 **17 个**、RF 层 **19 个**。

---

## 2. 判定点结果明细

### 2.1 判定点① 驱动声明（G3，只读取证）

`iw phy phy0 info` 与 `iw phy phy1 info` 输出（两 phy 完全一致，原文）：

```
valid interface combinations:
     * #{ IBSS } <= 1, #{ AP, mesh point } <= 16, #{ managed } <= 19,
       total <= 19, #channels <= 1, STA/AP BI must match,
       radar detect widths: { 20 MHz (no HT), 20 MHz, 40 MHz, 80 MHz, 160 MHz }
```

- `#{ managed } <= 19`：单频段 19 个 STA 上限，与 mt76 源码 `MT7915_MAX_INTERFACES=19` 一致，与 BPI-R3 相同
- `total <= 19`：**AP 与 STA 共享总额度**（19 STA + 1 AP = 20 会被拒 → 共存工况上限 18 STA + 1 AP）
- `#channels <= 1`：单信道约束，STA 关联会把本 radio 的 AP 信道拉过去（与 BPI 相同，实测确认）

模块栈（`lsmod`）：`cfg80211 / mac80211 / mt76 / mt76_connac_lib / mt7915e` 全部加载，**无 `mt_wifi`、无 `conninfra`**（私有驱动彻底退出）。

### 2.2 判定点② 上限实测

**判定口径**（写给后续复测者）：
- **关联（RF 真值）** = `iwinfo <netdev> assoclist` 非空（同 spec `get_associated_states` 口径）
- **IP** = `ifstatus <net>` 的 `ipv4-address[0].address`
- **峰值** = 测试过程中观察到的最大同时计数；**稳态** = 停止操作后观察 3~7 分钟的保持计数
- ⚠️ 取 IP 必须用 `jsonfilter -e "@['ipv4-address'][0].address"`——`@.ipv4-address` 的**连字符键会求值失败返回空**（本测试踩坑，产生过假阴性）

#### 5G（radio1，判定点② 主数据，用户指令"只测 5G"）

| 轮次 | 条件 | 创建 | RF 关联 | 完整链路(assoc+IP) | 备注 |
|------|------|------|---------|--------------------|------|
| 并行-1（29dBm 默认功率） | 19 个同时加 | 19/19 | 峰值 10/19 且仍在爬 | 0 | reason=15 死亡螺旋、udhcpc 每 ~8s 被 SIGTERM |
| 并行-2（**10dBm**） | 19 个同时加 | 19/19 | **19/19**（t+75s 达成，300s 全稳） | 0 | 关联层满分；DHCP 被 GTK/rekey 风暴压死（114 次 rekey 事件） |
| **逐个递增坡道（10dBm）** | 一个一个加，每个等绑定才继续 | 18/18 | 18/18（含第 18 个握手完成） | **峰值 17**（idx 0~16 绑定 192.168.88.4~23） | **按用户规则停在第 18 个**（其 240s DHCP 未完成），未加第 19 个 |
| 停止后稳态 | 观察 ~7 分钟 | — | 18/18 维持 | **15~17 动态平衡**（17→16→14→15） | AP 侧 `reason=7` 踢人 ×10（~1.4 次/分），被踢者自动重连重绑 |

- **`N1_base = 17`（峰值，逐个递增口径）/ ~15（稳态）**
- 单 STA 基线：82 秒完成全链路（关联→WPA2→租约 192.168.88.7→默认路由），链路稳定无抖动；`power_save=off`、SNR 56、RX 309Mbps（HE-MCS6）

#### 2.4G（radio0，用户中途暂停）

| 观察 | 结果 |
|------|------|
| 首次单 STA smoke | ✅ 完整成功：关联+WPA2+租约 **192.168.88.14**（191 秒绑定，默认路由/DNS 齐全） |
| 随后 | ❌ 目标 AP 2.4G 射频对本机 **auth 黑洞**（`send auth try 3/3 → timed out` ×11，backoff 涨至 120s），断开前收到过 `WNM Disassociation Imminent`（疑似 AP 频段转向） |
| 6 STA 并行 | 创建成功，出现 `reason=WRONG_KEY`（同密码 5G 成功过）→ AP 侧异常 |
| 19 个并行创建 | ✅ 19/19 netdev 全部就位（`phy0-sta0..18`），零 ENOSPC |
| **`N0_base`** | **未完成**（用户指令暂停 2.4G；创建能力已证，关联/计数未测）⏸ |

#### 共存工况（`N0_coexist`）

**未执行**（计划 Step 4 的 5G 适配版和 2.4G 版均未跑）⏸。理论额度：`AP + STA ≤ 19` → 预期 18 STA + 1 AP。

### 2.3 判定点③ 双频并发

**未执行**（依赖 2.4G，用户暂停）⏸。理论合计：基准 19+19=38，共存 18+18+2AP=38。

---

## 3. 归因证据（固件侧 vs AP 侧）

### 3.1 固件/驱动侧——达标（重构可依赖）

- **创建零拒绝**：两轮 19/19 创建，`logread` 无 `no free` / `ENOSPC`；`mt7915_add_interface` 从未拒绝
- **关联能力完整**：并行 19/19（10dBm）、逐个 18/18；每个 STA 都走到 `WPA: Key negotiation completed [PTK=CCMP GTK=CCMP]`
- **单 STA 全链路稳定**：560s+ 无抖动、无 reason 断开
- **`power_save=off`**（出厂即关，不是省电问题）
- RF 质量优异：SNR 56、RX 309Mbps —— 不是信号问题

### 3.2 AP 侧（TP-Link_579A）——全部限制的来源

| 现象 | 证据 | 触发条件 |
|------|------|----------|
| 四次握手超时踢人 | `CTRL-EVENT-DISCONNECTED reason=15` | 19 个并行加入时 |
| AP 主动驱逐 | `reason=7`（class3 frame from nonassociated）×10 | 17~18 并发稳态期，~1.4 次/分 |
| 密钥错乱 | `TEMP-DISABLED reason=WRONG_KEY`（×2 实例） | 高并发 rekey 期间 |
| 组密钥风暴 | 114 次 rekey/GTK 事件；断开前有 `WNM Disassociation Imminent` | 每次客户端加入触发全员 GTK 重绑 |
| 并发 DHCP 容量 | 单 STA 可绑定（82s）；逐个加到 **第 18 个** 240s 无法完成 | 同时租约 ~17 为上限 |
| DHCP 路径本身慢/丢 | 单 STA discover→offer 延迟可达 150s；OFFER 后 REQUEST 需重发数轮才等来 ACK | 与客户端数无关的固有慢 |
| 2.4G 专属 | auth 黑洞 ×11、WNM 转向通告、WRONG_KEY | 首次成功断开后开始 |

**统一机理**：消费级 TP-Link 在多客户端下的 **join→GTK rekey→握手超时→掉线重连** 死亡 DHCP 永远活不过 8 秒）；逐个递增把这个风暴拆开后，才跑出 17 的真实容量。

### 3.3 关键操作发现：**发射功率是硬开关**

- 默认 27/29dBm + 距离极近（对端信号 -15/-16dBm）→ 接收饱和 → 并行关联只能 9~10/19
- **`uci set wireless.radio1.txpower='10'` 后 → 19/19 关联**（饱和假设证实）
- 重构含义：**工具必须感知/管理 txpower**，近距离测试场景默认降功率

---

## 4. 关键命令输出摘录（证据原文）

```
# 判定点①（两 phy 相同）
valid interface combinations:
     * #{ IBSS } <= 1, #{ AP, mesh point } <= 16, #{ managed } <= 19,
       total <= 19, #channels <= 1, STA/AP BI must match, ...

# 双 radio 就位（iw dev，判定点①的另一半）
phy#1
	Interface phy1-ap0
		addr c0:2d:2e:53:c0:13
		ssid ImmortalWrt
		type AP
		channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz
phy#0
	Interface phy0-ap0
		addr c0:2d:2e:53:c0:12
		ssid ImmortalWrt
		type AP
		channel 1 (2412 MHz), width: 20 MHz, center1: 2412 MHz

# 模块
cfg80211 692224 4 mt7915e,mt76_connac_lib,mt76,mac80211
mac80211 921600  3 mt7915e,mt76_connac_lib,mt76
mt76      94208   2 mt7915e,mt76_connac_lib
（无 mt_wifi / conninfra）

# 官方固件"无线重启"路径实测（25.12.2，本机）
$ ls /etc/init.d/wireless
ls: /etc/init.d/wireless: No such file or directory
$ ubus call rc init '{"name":"wireless","action":"restart"}'
Command failed: ubus call rc init {"name":"wireless","action":"restart"} (Not found)

# 包管理实测（本机）
$ apk --version        → apk-tools 3.0.5, compiled for aarch64.
$ which tcpdump        → (空)  ← tcpdump 当前未安装（-n 后清空），需重装

# 并行-2（10dBm）
[75s] SUMMARY assoc=19 ip=0 total=19   ← 300s 内保持 19/19

# 逐个递增坡道（最终轮）
STEP_OK index=0 ... STEP_OK index=16     ← 前 17 个每步 20~30s 完成绑定
RAMP_STOP at index=17: DHCP not complete within 240s
--- final status ---
SUMMARY assoc=18 ip=17 total=18
0 dev=phy1-sta0 assoc=1 ip=192.168.88.7
...
16 dev=phy1-sta16 assoc=1 ip=192.168.88.23
17 dev=phy1-sta17 assoc=1 ip=-            ← 第18个: 关联✓握手✓ DHCP✗

# AP 侧归因
phy1-sta3: CTRL-EVENT-DISCONNECTED bssid=00:ff:00:41:57:9c reason=15
phy1-sta12: CTRL-EVENT-DISCONNECTED ... reason=7
phy0-sta3: CTRL-EVENT-SSID-TEMP-DISABLED ... reason=WRONG_KEY
netifd: staT1_6_net: udhcpc: received SIGTERM   ← 接口抖动杀死 DHCP
```

---

## 5. 迁移执行记录（可复现路径）

1. **备份**（PC 侧 `firmware/backup-rax3000me/`）：`bl2(1MB)` `fip(2MB)` `factory(2MB,永不写)` `uboot-env(空)` `fit 卷(58MB, 当前可启动系统)` —— 全部 sha256 记录于设计文档 §4.5
2. **预检**：六镜像 PC+路由双侧 sha256 = 官方值；`sysupgrade -T` EXIT=0
3. **U-Boot 救援通道盘点（G1）**：RESET 进 `192.168.1.1`，U-Boot 2022.07 (2025-03)，**仅系统固件上传页**（无 BL2/FIP 单独刷写、无 DDR 信息）
4. **刷机（G2 用户放行）**：`sysupgrade -n`（配置不保留）→ 新系统 6 分钟内上线（192.168.1.1）
5. **入口建立**：新系统 root 无密码 → raw-transport `auth_none` 验证板型（25.12.2 / cmcc,rax3000me）→ 生成 PC ed25519 公钥装入 `authorized_keys` → CLI `BatchMode=yes` 免密可用；known_hosts 旧主机密钥清理
6. **意外与处置**：第一次 RESET 长按触发过 **firstboot**（root 密码被清）——经 none-auth 恢复为说明书记载的 `password`（后随 `-n` 刷机自然重置）；等待循环的 `Test-Connection -TimeoutSeconds` 参数 bug 曾造成假 TIMEOUT（以 DHCP 记录+用户目视纠正）
7. **G3**：判定点① 通过（§2.1）

---

## 6. BPI 工具重构依据（核心章节）

### 6.1 兼容矩阵（spec §9 的实测修正版）

| mtwifi 时期的适配项 | 新固件（mt76/25.12.2）实测 |
|---|---|
| 1. `rc init wireless restart` 失败 | ❌ **仍然失败——修正预期！** 官方固件同样**没有** `/etc/init.d/wireless`（`rc init` → Not found）。**必须改用 `wifi reload` 或 `ubus call network reload`**（netifd 有 `reload` 方法） |
| 2. `_get_phy_name` radioN→phyN | ✅ 恢复正确（`radio0/1` → `phy0/1`，标准命名） |
| 3. `channel='auto'` 崩溃 | ✅ 消失（官方默认数值信道 `1`/`36`） |
| 4. `iw list` 不可用 / max_stas 正则 | ✅ `iw list` 可用；输出含 `#{ managed } <= 19`，工具正则 `#\{\s*managed\s*\}\s*<=\s*(\d+)` 可直接命中 |
| 5. opkg vs apk | ✅ apk 命令存在（实测 `apk-tools 3.0.5`）；tcpdump 当前未安装（实测，`-n` 后清空）→ 需重装；⚠️ 捆绑 `firmware/*.apk` 兼容可装为**推断**（同代同架构，未实测） |
| 6. 风扇面板误显示 | ⚠️ **未复测**（本机预期仍无 hwmon 风扇；`has_fan_hardware()` 忽略退出码的代码 bug 仍在） |
| 7. SSH 密钥 | ✅ **本机已装 PC 公钥**（`BatchMode=yes` 实测 KEY_OK）；工具侧密码登录支持仍可选 |
| 8. i18n 硬编码 phy0/phy1 | ✅ 恰好正确 |
| 9. 扫描无 `frequency` 字段 | ⚠️ **仍无**（新系统字段：`ssid/bssid/channel/mhz/signal/encryption/band/channel_width/primary_channel…`，只有 `mhz`）——显示频率仍需兼容处理 |

**其他实测可用**（重构可直接依赖）：
- HTTP ubus `session.login` root/**空密码** → True（`UbusClient` 零改动可用）
- 产品 `ssh_utils.upload_file`（`ssh cat >` 通道）✅ 实测 rc=0
- CLI 免密 ssh（公钥）✅
- `iwinfo scan {device: phy0/phy1}` ✅（加密字段 `wpa/auth/ciphers` 结构与工具解析器兼容）

### 6.2 操作模式建议（本次测试血泪换来的设计输入）

1. **逐个递增添加，而非并行突发**——并行加入触发 AP 的 GTK 重绑风暴（114 次 rekey → reason15 死亡螺旋，IP 全灭）；逐个添加每步仅 20~30 秒即全员绑定。**工具的"批量建 VIF"应实现为带绑定确认的串行循环**。
2. **每步 DHCP 等待窗口 ≥240s**——新客户端完整 DORA 实测 82~110s（快路径重绑仅 20~30s）；OFFER 延迟最坏 ~150s。
3. **txpower 感知/管理**——默认 27~29dBm 在近距离下导致接收饱和（并行关联 9/19 → 10dBm 后 19/19）。工具应：(a) 记录当前 txpower；(b) 提供降功率选项（建议近距离测试 10~17dBm）；(c) 把它写进测试报告口径。
4. **环境前置体检（新增功能建议）**——开测前检查：AP 并发租约容量（池大小+现网客户端数）、频段转向/智能连接是否开启、目标信道拥塞、本机 txpower 与距离。本次全部摩擦都源于此，体检可把 2 小时的现场归因变成 1 分钟的开工拦截。
5. **单信道约束照旧**：STA 关联把本 radio 的 AP 拉到目标信道（实测 radio1 AP 36→44 跟随）；`total ≤ 19` 意味着**共存工况 = 18 STA + 1 AP**，工具展示额度时要按此扣减。
6. **测量口径固定**：RF 真值用 `iwinfo <dev> assoclist`；IP 用 `ifstatus`（jsonfilter 连字符坑见 §2.2）；报告区分**峰值**与**稳态**（本次 17 vs 15 的差异就是被 AP 踢人造的）。
7. **ENC 取值**：以扫描结果为准（本 AP = WPA2-PSK only → `psk2`；工具生成配置不应写死 `sae-mixed`）。
8. **凭据状态基线**：`-n` 后 root 空密码 + LuCI 403（裸 GET）——工具首次连接流程需兼容"空密码 SSH（auth_none/密码皆可）+ 公钥安装"，而不是假设已设密码。

### 6.3 判定阈值建议（供工具的验收模板）

| 判定 | 通过条件 | 本次实测 |
|------|----------|----------|
| 驱动声明 | 双 phy `managed ≤ 19` | ✅ |
| 创建 | N/19 全 netdev 就位、零 ENOSPC | ✅ 19/19 |
| RF 关联 | 目标 N 全部 assoclist 非空（观察 ≥60s） | ✅ 峰值 19、坡道 18 |
| 完整链路 | 全部 assoc + 独立 IP + 默认路由 | ✅ 峰值 17 / 稳态 15 |
| 稳态保持 | 5 分钟内计数不衰减 | ⚠️ AP 侧衰减（reason7）——环境指标，非设备指标 |

---

## 7. 未完成项与第二轮输入

| 项 | 状态 | 说明 |
|----|------|------|
| 判定点③ 双频并发 | ⏸ 未做 | 需解禁 2.4G（且 2.4G 目标 AP 有 auth 黑洞待解——换 AP 或等冷却） |
| 共存工况（18 STA + 1 AP） | ⏸ 未做 | 计划 Step 4；5G 版可直接跑（额度 19 已知） |
| 2.4G `N0_base` | ⏸ 未做 | 创建已证 19/19；关联计数待环境解决 |
| 打流（TCP/UDP） | ⏸ 第二轮 | **打流端已就位**：PC「lan」网卡 192.168.88.2 就在 TP-Link LAN 上（Dhcp），无需新设备 |
| 稳定性 soak（24h） | ⏸ 第二轮 | 本次最长连续观察 ~7 分钟 |
| 工具端到端（扫描/建删/抓包/装包） | ⏸ 第二轮 | 前置输入全部就绪（§6.1 矩阵） |
| fan 面板复测 | ⏸ 第二轮 | 顺带修 `has_fan_hardware()` 退出码 bug |

**第二轮立项建议**：以 §6.1 矩阵 + §6.2 操作模式为重构输入，先做"环境体检 + 逐个递增创建"两个核心改动，再跑工具端到端与共存/打流验证。

---

## 附录 A：脚本与工具清单（`.recon/`，均为一次性验证工具，不进产品代码）

| 文件 | 用途 |
|------|------|
| `sta_bulk_test.sh` | `add/status/del <radio> [N]` 批量 STA 管理与计数（status 含 SUMMARY 行） |
| `ramp_sequential.sh` | 逐个递增坡道：加一个等绑定，失败即停（240s 窗口） |
| `verify_g3.py` / `verify_clean.py` | 判定点① / 终态残留验证（任务完成门） |
| `p5_survey.py` / `p5_ssid_inventory.py` | AP 扫描取证与周边 SSID 清单 |
| `t_compat.py` / `do_sysupgrade.py` / `install_pubkey.py` | 上传校验 / 刷机 / 公钥安装 |
| `sta_test.py`（mtwifi 期） | 前序"每频段 1 STA"三级证据实验（含回滚） |

## 附录 B：备份与哈希

- 五项分区备份：`firmware/backup-rax3000me/`（含 factory 校准与可回滚系统镜像），哈希见设计文档 §4.5
- 刷机镜像：`firmware/rax3000me-25.12.2/`（六文件，sha256 与官方 `sha256sums` 一致）

## 附录 C：关键时间线（2026-12-19 主测试日）

```
12:44  坡道三跑启动（修复 jsonfilter + 算术括号后）
12:45  index0 关联（首帧即收到 OFFER）
12:46:26  单 STA 首次绑定 192.168.88.7（82s）
13:01~13:06  index1→16 每步 20~30s 依次绑定
13:06:47  index17（第18个）加入：关联+握手成功，DHCP 未完成
13:10:47  240s 窗口耗尽 → RAMP_STOP（bound=17/attempted=18）
13:12~13:13  AP 开始 reason=7 驱逐，稳态 15~17 动态平衡
14:0x  清理完成，双 AP 恢复默认，终态验证 6/6 PASS
```
