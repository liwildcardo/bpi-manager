# RAX3000Me mt76 迁移实施计划（刷机 + 多 STA 有效性验证）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 CMCC RAX3000Me 样机刷入 ImmortalWrt 25.12.2（mt76 驱动），并用三判定点回答"多 STA 模拟是否有效、实际上限是多少"。

**Architecture:** 纯运维执行计划（无产品代码改动）：方案 A 直接 `sysupgrade -n`（不碰引导分区），分 6 个任务推进，每个任务自带验证命令与门（gate）；失败分支全部指向已验证的 U-Boot web 救援通道与五项本地备份。验证用一次性 shell 脚本（`.recon/sta_bulk_test.sh`），不进产品代码。

**Tech Stack:** ImmortalWrt/OpenWrt 运维（uci、wifi、iwinfo、iw、sysupgrade）、POSIX shell、Python(paramiko) 上传/登录辅助（复用 `.recon/` 既有脚本模式）、Windows PC 网络配置（netsh/Get-NetIPConfiguration）。

**Spec:** [docs/superpowers/specs/2026-12-18-rax3000me-mt76-migration-design.md](../specs/2026-12-18-rax3000me-mt76-migration-design.md)（计划从 spec 推导；执行者须同读）

## Global Constraints

- 目标固件（唯一允许刷入的系统镜像）：`immortalwrt-25.12.2-mediatek-filogic-cmcc_rax3000me-squashfs-sysupgrade.itb`，sha256 `f67dda65ace044829237ccdaddb6181612a635f0a45ff8f0846dd53c92431aef`（本地 `firmware/rax3000me-25.12.2/`，已双侧校验）
- 救援镜像：`immortalwrt-25.12.2-mediatek-filogic-cmcc_rax3000me-initramfs-recovery.itb`，sha256 `124f5493fe65dd17a63a438c521f1530ac6c898ec0f51c32ffec10df81f8e556`
- 铁律：**不写 factory 分区；不用 `sysupgrade -F`；本轮不写 bl2/fip 引导分区；sysupgrade 必须带 `-n`**
- 三道门，缺一不进下一任务：**G1** = Task 1 救援通道盘点通过；**G2** = Task 2 `sysupgrade -n` 前用户现场 go；**G3** = Task 3 判定点① `#{ managed } <= 19` 两 phy 均出现
- 测试上游 AP（用户 2026-12-18 指定）：SSID `TP-Link_579A`，密码 `56437973`
- 判定预期值：`#{ managed } <= 19`、`#channels <= 1`；上限记录口径：基准工况 19 / AP 共存 18+1；双频合计 36~38
- 第一轮交付物 = **有效性结论 + 实际上限数字 + 阻塞点**；打流、24h 稳定性、工具端到端、代码适配均属第二轮，本计划不做
- 刷机后 LAN：`192.168.6.1` → `192.168.1.1`；PC「以太网 3」全程保持 DHCP（不恢复旧静态配置，原因见 Task 6）
- 回滚材料（只读保留）：`firmware/backup-rax3000me/` 五项，其中 fit 卷 61,202,432 字节、sha256 `223061a4878154c8…`
- 仓库里 `src/`、`tests/` 存在他人未提交改动——**本计划禁止触碰，提交只允许 `git add` 指定的 docs 文件**

## Review Focus

1. **新系统 SSH 空密码登录可能被拒** → 无入口则 Task 3-6 全部卡死。钉在 Task 2 Step 6：主路径 paramiko 空密码，失败即走 LuCI 设密码 fallback，两者都验证过才继续。
2. **TP-Link_579A 的加密类型/频段覆盖未知** → 关联失败会被误判成"驱动无效"。钉在 Task 4：先扫描取证（加密字段、2.4G/5G 是否同 SSID），再做单 STA smoke test，失败先换加密重试一次，仍失败归因为 AP 侧并停。
3. **TP-Link DHCP 池 < 19** → 后半段 STA 关联成功却拿不到 IP，上限假性偏低。钉在 Task 4 Step 3（容量确认）+ Task 5 Step 5（status 必须区分"未关联"与"已关联无租约"两类失败）。
4. **测试残留污染终态与共存数据**（test sections 残留、AP 忘记恢复）。钉在 Task 5 Step 6：清理后 `uci show wireless | grep staT` 必须为空、双 AP 恢复在线才允许进 Task 6。
5. **刷机窗口断电/新镜像不启动** → 变砖风险。钉在 Task 2 Step 8 失败分支：RESET→uboot 刷 recovery.itb→重刷 sysupgrade；再失败则 recovery 环境回写 fit 卷备份；P2（Task 1）已先验证救援通道存在。

---

### Task 1: P2 — U-Boot 救援通道盘点（G1，需用户在场）

**Files:**
- Create: `.recon/p2_pc_netconfig_before.txt`（PC 网络现状存档）
- Create: `.recon/p2_uboot_inventory.md`（盘点记录）
- 无产品代码改动

**Interfaces:**
- Consumes: 样机说明中的 U-Boot 进入方法（spec 附录 A）；PC 有线口「以太网 3」当前接路由器 LAN
- Produces: **G1 判定**（救援通道可用与否）；U-Boot 能否刷 BL2/FIP、是否显示 DDR 信息（方案 B 预备情报）

- [ ] **Step 1: 存档 PC「以太网 3」当前网络配置**

Run: `Get-NetIPConfiguration | Where-Object {$_.IPv4Address} | Out-File .recon/p2_pc_netconfig_before.txt; Get-NetIPConfiguration | Format-Table InterfaceAlias,IPv4Address -AutoSize`
Expected: 文件生成；输出中「以太网 3」为 192.168.6.130/24（记录是 DHCP 还是静态：`Get-NetIPInterface -InterfaceAlias '以太网 3' -AddressFamily IPv4 | fl InterfaceAlias,Dhcp`）

- [ ] **Step 2: 「以太网 3」切为 DHCP**

Run: `Set-NetIPInterface -InterfaceAlias '以太网 3' -AddressFamily IPv4 -Dhcp Enable; ipconfig /release '以太网 3'; ipconfig /renew '以太网 3'`
Expected: 拿到 192.168.6.x（当前系统仍在服务 DHCP）

- [ ] **Step 3: 用户操作 —— 进 U-Boot web**

用户执行：网线保持插 LAN 口 → 牙签按住 RESET 不放 → 通电 → 约 10 秒松开 → PC 浏览器开 `http://192.168.1.1`
Expected: 浏览器出现 U-Boot 管理页（若 PC 未拿到 192.168.1.x，先 `ipconfig /release && ipconfig /renew` 再试）

- [ ] **Step 4: 盘点页面能力并记录**

逐项记录到 `.recon/p2_uboot_inventory.md`：① 页面/菜单列表；② 固件上传页接受的文件类型（仅系统固件？还是也能单独刷 BL2/preloader、FIP/uboot？）；③ 是否显示 DDR 型号、内存大小等硬件信息；④ 顺手拍一张页面照片
Expected: 记录文件生成，②③ 有明确答案（"有/无"）

- [ ] **Step 5: 判定 G1**

判定规则：**能看到固件上传页 = 救援通道可用 = G1 通过**；BL2/FIP 能力与 DDR 信息仅作为方案 B 情报记录，不阻塞
Expected: G1 通过（记录写明）；若连上传页都没有 → G1 失败 → **停止本计划**，回报 spec 设计者

- [ ] **Step 6: 退出 U-Boot，验证回到当前系统**

用户操作：断电 → 正常通电（**不按 RESET**）
Run: `ssh -o StrictHostKeyChecking=no -o ConnectTimeout=5 root@192.168.6.1 "cat /etc/openwrt_release | head -2"`（需密码 `password`；无交互通道时用 paramiko）
Expected: 返回 ImmortalWrt 24.10-SNAPSHOT —— 当前系统完好

---

### Task 2: P3 — 刷机（方案 A，G2 放行）

**Files:**
- 依赖（已就绪）：`firmware/rax3000me-25.12.2/*.itb`、`.recon/t_compat.py`（上传+sha256+`-T` 一体脚本）
- 无产品代码改动

**Interfaces:**
- Consumes: G1 通过；PC「以太网 3」已 DHCP；镜像与哈希（Global Constraints）
- Produces: 可 SSH 登录的新系统（root + **PC 公钥**，`ssh -o BatchMode=yes` 免密可用）——Task 3-6 全部依赖此入口

- [ ] **Step 1: 重传镜像 + 双侧校验 + `-T` 预检**（P2 的重启已清空 `/tmp`）

Run: `python .recon/t_compat.py`
Expected: `local sha256 = f67dda65ace04482…`、路由器侧 sha256 相同、`EXIT=0`

- [ ] **Step 2: G2 —— 用户现场 go/no-go**

向用户逐条复述：即将 `sysupgrade -n`（配置不保留、WiFi 中断数分钟、之后 LAN 变 192.168.1.1、救援通道已验证可用）
Expected: 用户明确说"刷"；**未获确认不得执行 Step 3**

- [ ] **Step 3: 执行刷机**

Run: `python -c "import paramiko; c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy()); c.connect('192.168.6.1',22,'root','password'); _,o,e=c.exec_command('sysupgrade -n /tmp/sysupgrade.itb', timeout=300); print(o.read().decode(), e.read().decode())"`
Expected: 输出含升级/重启提示，SSH 连接随重启断开；**8 分钟内不得重复操作**

- [ ] **Step 4: 等待新系统上线**

Run（循环，每 15s 一次）: `ipconfig /renew '以太网 3'; ping -n 2 192.168.1.1`
Expected: ≤8 分钟内 ping 通；`ipconfig` 显示「以太网 3」拿到 192.168.1.x

- [ ] **Step 5: 登录验证板型与版本（主路径：root 空密码）**

Run: paramiko `connect('192.168.1.1', 22, 'root', '', timeout=10, allow_agent=False, look_for_keys=False)` 后 `ubus call system board`
Expected: `version: 25.12.2`、`board_name: cmcc,rax3000me`

- [ ] **Step 6: 登录 fallback（仅 Step 5 被拒时）**

用户操作：浏览器开 `http://192.168.1.1`（LuCI 首次登录设置 root 密码）
Run: 改用该密码重复 Step 5
Expected: 板型与版本验证通过；密码记入 `.recon/p2_uboot_inventory.md` 附录（本机本地文件）

- [ ] **Step 7: 装 PC 公钥（ssh_utils 只支持密钥登录）**

Run: `if (-not (Test-Path ~/.ssh/id_ed25519.pub)) { ssh-keygen -t ed25519 -N '""' -f ~/.ssh/id_ed25519 }`；再用 paramiko 把 `~/.ssh/id_ed25519.pub` 追加到 `/root/.ssh/authorized_keys`（`mkdir -p /root/.ssh; chmod 700 /root/.ssh; cat >> ...`）
Run 验证: `ssh -o BatchMode=yes -o StrictHostKeyChecking=no root@192.168.1.1 "echo KEY_OK"`
Expected: `KEY_OK`

- [ ] **Step 8: 失败分支（仅 Step 4 超时或 Step 5/6 均失败）**

1. 用户 RESET 进 U-Boot → 上传 `...-initramfs-recovery.itb`（先按 sha256 `124f5493…` 校验）→ Update → recovery 系统起后（`192.168.1.1`，fail-safe 网络）
2. 在 recovery 中重传 sysupgrade 镜像 → `sysupgrade -n /tmp/sysupgrade.itb` 重试一次
3. 仍不启动 → recovery 中上传 `firmware/backup-rax3000me/mtd0-fit-volume.bin`（61,202,432 字节，sha256 `223061a4…`）→ `ubiupdatevol /dev/ubi0_2 /tmp/mtd0-fit-volume.bin` → 重启回到原 mtwifi 系统 → **停止计划，回报**
Expected: 落在"新系统可用"或"原系统已回滚且计划停止"两种状态之一，绝不悬空

---

### Task 3: P4 — 判定点① 驱动验证（G3，只读）

**Files:** 无（只读取证；输出摘录进最终报告）

**Interfaces:**
- Consumes: Task 2 产出的免密 SSH 入口
- Produces: **G3 判定** + `iw phy` 组合声明原文（报告素材）

- [ ] **Step 1: 确认 mt76 栈取代了 mtwifi**

Run: `ssh root@192.168.1.1 "lsmod | grep -E 'mt76|mac80211|mt_wifi|conninfra'"`
Expected: 出现 `mac80211`、`mt76`（及 mt7915 系）模块；**无** `mt_wifi`、`conninfra`

- [ ] **Step 2: 确认双 phy 就位**

Run: `ssh root@192.168.1.1 "iw dev"`
Expected: `phy#0`（2.4G）与 `phy#1`（5G）各带一个 wlan 接口

- [ ] **Step 3: 取证接口组合声明（G3 核心）**

Run: `ssh root@192.168.1.1 "iw phy phy0 info | grep -A15 'valid interface combinations'; echo ====; iw phy phy1 info | grep -A15 'valid interface combinations'"`（输出存入报告素材）
Expected: **两个 phy 的组合块中均出现 `#{ managed } <= 19`**，且组合内 `#channels <= 1`

- [ ] **Step 4: 确认无线配置为标准命名**

Run: `ssh root@192.168.1.1 "uci show wireless | grep -E 'wireless.radio[01]=|channel='"`
Expected: `radio0`/`radio1` 两节，channel 为数值（非 `auto` 字符串）

- [ ] **Step 5: G3 判定**

规则：Step 3 两 phy 均见 `<= 19` → **G3 通过**，进 Task 4；任一缺失 → **停止**，把完整 `iw phy phyX info` 输出写入报告"阻塞点"并回报（spec R6 分诊）
Expected: 判定结果明确记录

---

### Task 4: P5 前置 — 上游 AP 摸底与容量核实

**Files:**
- Create: `.recon/p4_ap_survey.md`（扫描取证 + smoke 结果）

**Interfaces:**
- Consumes: G3 通过；AP 凭据 `TP-Link_579A` / `56437973`
- Produces: AP 的频段/信道/加密参数（Task 5 脚本输入）；**单 STA 关联链路已通**的证据；DHCP 容量结论

- [ ] **Step 1: 双频扫描取证**

Run: 复用 `.recon/http_ubus_test.py` 的模式（`UbusClient('192.168.1.1')`，login root/空密码或已设密码），对 `phy0`、`phy1` 各调一次 `iwinfo scan`，过滤 SSID=`TP-Link_579A` 的条目
Expected: 记录 TP-Link_579A 在 **哪些频段出现**（2.4G？5G？）、信道、`encryption` 字段原文；**若仅单频段有此 SSID → 记录并回报用户**（判定点③ 可能需换 AP/SSID）

- [ ] **Step 2: 单 STA smoke test（关联链路验证）**

Run: 手工等价于 Task 5 脚本的单条操作——`uci set wireless.sta_smoke=wifi-iface` 及其各 option（`device radio0, mode sta, ssid TP-Link_579A, encryption sae-mixed, key 56437973, network sta_smoke_net`）+ `uci set network.sta_smoke_net=interface`（`option proto dhcp`）→ `uci commit wireless; uci commit network; wifi reload`；然后轮询 ≤60s：`ifstatus sta_smoke_net`
Expected: `up: true`、`ipv4-address` 非空、`device` 指向 wlan0-x

- [ ] **Step 3: 关联失败时的归因重试（仅失败触发）**

按 Step 1 的 encryption 字段改 `encryption`（`psk2` 或 `sae`）→ commit → `wifi reload` → 再等 60s
Expected: 成功 → 继续；**再次失败 = AP 侧问题（非驱动）→ 停止并回报**，附 `logread | grep -E 'wpa|assoc' | tail -20`

- [ ] **Step 4: DHCP 容量确认**

Run: 记录 smoke STA 的 IP 与租约（`ifstatus sta_smoke_net` 的 `dhcpserver`/`leasetime`）；**请用户确认 TP-Link DHCP 地址池 ≥ 19**（用户查 TP-Link 管理页或凭经验确认）
Expected: 用户确认池 ≥19（不足 → 用户调池后再继续）；同时记录租约网段（第二轮打流端选型的输入）

- [ ] **Step 5: 清理 smoke**

Run: `uci -q delete wireless.sta_smoke; uci -q delete network.sta_smoke_net; uci commit wireless; uci commit network; wifi reload`
Expected: `uci show wireless | grep sta_smoke` 为空

---

### Task 5: P5 — 判定点②③ 批量实测

**Files:**
- Create: `.recon/sta_bulk_test.sh`（一次性测试脚本，**不进产品代码**）

**Interfaces:**
- Consumes: Task 4 的 AP 参数（SSID/PSK/加密/频段）、免密 SSH
- Produces: 三个数字——`N0_base`（radio0 基准上限）、`N1_base`（radio1 基准上限）、`N0_coexist`（AP 共存工况）+ 全部命令输出摘录（报告素材）

- [ ] **Step 1: 写 `sta_bulk_test.sh`**

接口（固定三子命令，环境变量 `SSID=TP-Link_579A PSK=56437973 ENC=sae-mixed` 可覆盖）：
```sh
sta_bulk_test.sh add <radio0|radio1> <N>   # 建 N 组 wifi-iface(mode=sta)+network(dhcp)，命名 staT<idx>_<i>（i 从 0 到 N-1）/ staT<idx>_<i>_net，uci commit && wifi reload
sta_bulk_test.sh status <radio0|radio1>    # 每 i 一行: idx / netdev(ifstatus device) / assoc(iwinfo <netdev> assoclist 非空=RF真值) / ip(ifstatus ipv4)；末行 SUMMARY assoc=X ip=Y total=N
sta_bulk_test.sh del <radio0|radio1>       # 删除该 radio 全部 staT_* section，uci commit && wifi reload
```
关键命令参考（判定逻辑按此实现，勿另辟蹊径）：
- 关联真值：`iwinfo <netdev> assoclist` 非空（spec `get_associated_states` 同款口径）
- IP：`ifstatus <net>` 的 `.ipv4-address[0].address`
- 上传：paramiko `exec_command("cat > /tmp/sta_bulk_test.sh")` + stdin 写入；`chmod +x`

- [ ] **Step 2: 基准工况 radio0 —— 关 AP，建 19 STA**

Run: `uci set wireless.default_radio0.disabled='1'; uci commit wireless; wifi reload` → `sta_bulk_test.sh add radio0 19` → 每 15s `status radio0`，轮询上限 300s
Expected: `SUMMARY assoc=19 ip=19` → `N0_base=19`；若 <19 记录实际值并进入 Step 5 归因

- [ ] **Step 3: 判定点③ —— radio0 STA 保持在线，radio1 同法建 19**

Run: `uci set wireless.default_radio1.disabled='1'; uci commit wireless; wifi reload` → `sta_bulk_test.sh add radio1 19` → 轮询 `status radio1` ≤300s；**同时** `status radio0` 复核仍在线
Expected: radio1 `assoc=19 ip=19` 且 radio0 未掉线 → **双频并发数据成立**（合计 38 或记录实际值）→ `N1_base=…`

- [ ] **Step 4: 共存工况 —— AP 回归**

Run: `sta_bulk_test.sh del` 不动；改用 `uci -q delete wireless.staT0_18`（删 radio0 第 19 个 STA → 18 个）+ `wifi reload` → 恢复 `uci set wireless.default_radio0.disabled='0'` → `wifi reload` → `status radio0` + `iwinfo wlan0 info`
Expected: 18 个 STA 仍 assoc/ip 齐全 **且** 默认 AP 在线 → `N0_coexist = 18+1`（与 spec 预期一致；不一致则记录实际组合）

- [ ] **Step 5: 失败归因（仅计数不足时执行）**

分诊顺序（输出全部存档）：① `status` 中 **assoc=0** → 查 `logread | grep -E 'wpa|mac80211' | tail -30`、扫描信道/加密是否匹配（AP 侧/信道约束）；② **assoc 满但 ip 缺** → DHCP 池耗尽（回到 Task 4 Step 4）；③ **部分 assoc**（如 17/19）→ `logread | grep -i 'no free'`、`iw phy phy0 info` 复核声明 → 驱动实际上限，如实记录为 `N`
Expected: 每次不足都有归因结论（AP 侧 / DHCP / 驱动上限），驱动上限即为有效结论的一部分，**不重试超过 1 次**

- [ ] **Step 6: 全量清理 + 终态验证（门：残留为零）**

Run: `sta_bulk_test.sh del radio0; sta_bulk_test.sh del radio1`；恢复 `default_radio0.disabled='0'`（radio1 同）→ `uci commit; wifi reload`
Run 验证: `uci show wireless | grep -c staT` → 期望 `0`；`uci show network | grep -c staT` → `0`；`iwinfo` 只见默认双 AP（`ImmortalWrt`/官方默认 SSID）在线
Expected: 三项验证全过才进 Task 6；有残留则手工清干净重验

---

### Task 6: 交付 — 验证报告与归档

**Files:**
- Create: `docs/superpowers/specs/2026-12-XX-rax3000me-mt76-validation-report.md`（XX=执行日；spec §10 的结论格式）
- Modify: `docs/superpowers/specs/2026-12-18-rax3000me-mt76-migration-design.md`（仅状态行 → 已执行，附报告链接）
- Modify: 无产品代码；提交仅限上述 docs 文件

**Interfaces:**
- Consumes: Task 3/5 的全部取证与三个上限数字
- Produces: 第一轮交付物——**有效性结论 + 实际上限 + 阻塞点**；第二轮立项输入

- [ ] **Step 1: 写验证报告**

内容必备：① 判定点① 组合声明原文（phy0/phy1）；② 判定点② `N0_base`/`N1_base`/`N0_coexist` 与判定口径；③ 判定点③ 双频并发合计；④ 关键命令输出摘录（lsmod、iw dev、SUMMARY 行、logread 归因行）；⑤ 结论：**有效/无效 + 实际上限数字 + 阻塞点（若有）**；⑥ 第二轮建议（打流端选型依据 Task 4 Step 4 记录的网段、稳定性、工具端到端、工具侧待修项清单——spec §9 表）
Expected: 报告落盘，结论一节可被非执行者独立读懂

- [ ] **Step 2: 更新设计文档状态行**

Run: 将 spec 状态行改为 `已执行（2026-12-XX）：结论见 [验证报告](…)` 
Expected: 链接可跳转

- [ ] **Step 3: 提交（只加指定文件）**

Run: `git add docs/superpowers/specs/2026-12-18-rax3000me-mt76-migration-design.md docs/superpowers/specs/2026-12-18-rax3000me-reuse-research.md docs/superpowers/plans/2026-12-18-rax3000me-mt76-migration.md docs/superpowers/specs/2026-12-XX-rax3000me-mt76-validation-report.md && git commit -m "docs: RAX3000Me mt76 migration validation report"`
Expected: 提交成功；`git status` 中 `src/`、`tests/` 的他人改动**仍未暂存**

- [ ] **Step 4: 向用户口头交付**

一句话结论 + 三个数字 + 阻塞点（如有）+ 第二轮是否启动的建议
Expected: 用户收到结论；第二轮（打流/稳定性/工具端到端/代码）待用户另行决定
