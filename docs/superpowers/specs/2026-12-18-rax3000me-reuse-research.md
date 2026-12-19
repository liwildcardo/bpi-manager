# CMCC RAX3000Me (ImmortalWrt) 复用 BPI VIF Manager 可行性调研存档

- **日期**: 2026-12-18
- **调研方式**: SSH (paramiko, root@192.168.6.1) 只读勘察 + 项目自身 `UbusClient` 链路实测 + 受控实机实验（已完整回滚）
- **复现脚本**: `.recon/` 目录（`ssh_recon.py` 只读勘察、`http_ubus_test.py` ubus 链路测试、`sta_test.py` STA 实验、`cmds*.txt` 命令批次）
- **结论**: ⛔ **暂停后续适配** —— 链路层基本可复用，但 mtwifi 驱动每频段仅支持 1 个 STA（整机 2 个），不满足多客户端接入的核心需求。

---

## 1. 结论摘要

| 维度 | 结论 |
|------|------|
| ubus/UCI/SSH 通信链路 | ✅ 可复用（项目 `UbusClient` 实测通过） |
| 扫描 (iwinfo scan) | ✅ 可用，但设备名须用 `ra0/rax0`（非 `phy0/phy1`） |
| 抓包 (tcpdump) | ✅ 开箱即用（设备已预装 tcpdump 4.99.5 + libpcap 1.10.5） |
| STA 创建/关联/DHCP 全链路 | ✅ 实测跑通 |
| **STA 数量** | ❌ **每频段 1 个、整机 2 个**（BPI 为每 radio 19 个） |
| 包安装 (.apk) | ❌ 设备为 opkg (24.10)，仓库捆绑的 apk (25.12) 装不上 |
| 风扇/温度面板 | ⚠️ 无风扇硬件；`has_fan_hardware()` 有 bug 会误显示 |

**最终决策（用户）**: STA 数量受限，不满足用途，暂停后续适配工作。

---

## 2. 目标设备信息

```
型号:       CMCC RAX3000Me (cmcc,rax3000me)
固件:       ImmortalWrt 24.10-SNAPSHOT r33648-ec9ef10efc
Target:     mediatek/filogic    Arch: aarch64_cortex-a53
内核:       Linux 6.6.133
无线芯片:   MediaTek MT7981 (DBDC 双频: 2.4G + 5G)
驱动:       MTK 私有 mtwifi 驱动（mtwifi-cfg 1-r2, hanwckf 开源配置层）
包管理:     opkg（非 apk）
资源:       RAM 512MB / overlay 43MB (可用 ~40MB)
LAN IP:     192.168.6.1
无线接口:   ra0 (2.4G AP), rax0 (5G AP), apcli0 (2.4G STA), apclix0 (5G STA)
```

无线 UCI 结构（与 BPI 的 `radio0/radio1` 完全不同）：
```
config wifi-device 'MT7981_1_1'   # type=mtwifi, phy=ra0,   band=2g, channel=auto, htmode=HE40
config wifi-device 'MT7981_1_2'   # type=mtwifi, phy=rax0,  band=5g, channel=36,   htmode=HE160
```

---

## 3. 通信链路实测（用项目自身的 `UbusClient`）

| 调用 | 结果 |
|------|------|
| `session.login` (root/password) | ✅ 成功 |
| `system.board` | ✅ 成功 |
| `uci get wireless` | ✅ 成功（4 个 section） |
| `iwinfo.scan {device: ra0}` | ✅ 23 条结果 |
| `iwinfo.scan {device: rax0}` | ✅ 64 条结果 |
| `iwinfo.scan {device: phy0}` | ❌ ubus error 4 Not found（设备名不匹配） |
| `network.wireless status` | ❌ Access denied（与 BPi 表现一致，工具已有绕过） |
| `network.interface dump` | ✅ 成功 |
| `rc init {name:wireless, action:restart}` | ❌ **ubus error 4 Not found** —— 设备无 `/etc/init.d/wireless`；工具 `_restart_wireless()` 的异常被 try/except 静默吞掉 → **VIF 变更将永不生效**（必须改用 `wifi reload`） |

扫描结果字段差异：无 `frequency` 键（只有 `mhz`，值为 0）→ 工具的 frequency 恒为 0；隐藏 SSID 条目无 `ssid` 键。

加密映射兼容：`mtwifi_defs.enc2dat` 覆盖工具 `_encryption_to_uci` 输出的全部取值（none/sae/sae-mixed/psk2/psk/psk-mixed）；不支持 `wep`。

---

## 4. 驱动栈差异（根本原因）

| | BPI-R3 Mini | RAX3000Me |
|---|---|---|
| 驱动 | mac80211 (mt76) | MTK 私有 **mtwifi** |
| phy 命名 | phy0/phy1 (radio0/radio1) | ra0/rax0 (MT7981_1_1/MT7981_1_2) |
| `iw dev` / `iw list` | ✅ | ❌ 空 / 不存在 |
| STA 接口 | 标准 managed VIF ×19 | apcli（驱动内建），每频段仅 1 个 |
| STA 配置 | wifi-iface mode=sta | 同样是 wifi-iface mode=sta（mtwifi-cfg 兼容此模型） |

---

## 5. STA 能力三级证据（核心结论）

### 5.1 证据一：设备源码

**`/lib/netifd/wireless/mtwifi.sh`**（netifd 驱动脚本）：
```sh
MTWIFI_MAX_APCLI_IDX=0                              # 第13行：STA 索引上限
mtwifi_vif_sta_set_data() {
    if [ ! $APCLI_IDX -gt $MTWIFI_MAX_APCLI_IDX ]; then   # 仅 idx=0 放行
        ifname="${MTWIFI_APCLI_IF_PREFIX}${APCLI_IDX}"     # → apcli0 / apclix0
        APCLI_IDX=$((APCLI_IDX+1))
    fi
    json_add_string "$MTWIFI_CFG_IFNAME_KEY" "$ifname"     # 第2个 STA → ifname="" → 跳过注册
}
```

**`/sbin/mtwifi_cfg`**（Lua 源码，全文已存档 `.recon/mtwifi_cfg_dump.txt`）：
```lua
-- 第375-377行
if apcli_num > 1 then
    nixio.syslog("err", "mtwifi-cfg: only support one apcli vif!")
end
-- 第398-418行：只有一组标量 dat 字段，遇到第一个 sta 即 break
dats.ApCliSsid / ApCliBssid / ApCliAuthMode / ApCliEncrypType / ApCliWPAPSK ...
```

**驱动 profile**：`/etc/wireless/mediatek/mt7981.dbdc.b0.dat` (2.4G) / `b1.dat` (5G) 每频段仅一组 `ApCli*` 字段。

### 5.2 证据二：实机动态实验

| 实验 | 操作 | 结果 |
|------|------|------|
| A | radio0 创建第 1 个 STA (`vif_test0`) | ✅ `netifd-mtwifi: add apcli0 to vifidx 1`；关联开放网络 "ImmortalWrt" (4A:66:D7:CA:28:2D, ch1)；DHCP 得 `192.168.199.191/24`，默认路由 via `192.168.199.1`，`ifstatus up:true` |
| B | radio0 创建第 2 个 STA (`vif_test1`) | ❌ **`mtwifi-cfg: only support one apcli vif!`** (user.err)；netifd 未为其分配 netdev；`ifstatus viftest1_net` → **`NO_DEVICE`**，永远无法启动 |
| C | radio1 创建 STA (`vif_test2`) | ✅ `netifd-mtwifi: add apclix0 to vifidx 1`；关联 5G (4A:66:D7:CA:28:2E, ch36)；DHCP 得 `192.168.199.165/24` |

→ **STA 创建 → 关联 → DHCP → 默认路由全链路真实跑通；第 3 个 STA（同频段第 2 个）在 netifd 层被拒绝。**

单信道约束与 BPI 相同：STA 关联会把所在 radio 的 AP 信道拉过去（实验中 2.4G AP 从 ch13 跟至 ch1）。

### 5.3 证据三：回滚验证

- 实验前后 `uci export wireless` / `uci export network` **md5 完全一致**
  （`563a40b0ede31f7b6c394455e05c8487` / `8dbcad1fcc62c7f9af867855d42508f6`）
- 终态：ra0 "ImmortalWrt-2.4G" ch13 HE40、rax0 "ImmortalWrt-5G" ch36 HE160，测试 section/netif 全部清除，apcli0/apclix0 回到 DOWN
- 设备 `/tmp/recon_wireless.bak`、`/tmp/recon_network.bak` 保留（tmpfs，重启即清）

---

## 6. 若继续适配所需的改动清单（存档备查）

1. **无线重启路径**: `_restart_wireless()` 的 `rc init wireless restart` 在此设备报 Not found → 改用 `wifi reload`（或 `ubus call network reload`）
2. **Radio/phy 解析**: `_get_phy_name()` 假定 `radioN→phyN` → 改读 UCI `option phy`（ra0/rax0）
3. **`get_radios()` 崩溃**: `int(entry.get("channel"))` 遇 `channel='auto'` 抛 ValueError → 需容错
4. **max STA 探测**: `iw list` 不存在 → `get_max_stas()` 恒回退 19（错误）→ 应按驱动判定为 1/radio
5. **包安装**: 设备为 opkg；`apk add --no-network` 失败，仓库 `firmware/*.apk` 为 25.12 格式不可用（当前设备已预装 tcpdump/libpcap，抓包不受影响）
6. **风扇面板**: 设备无 `hwmon1/pwm1*`；`has_fan_hardware()` 忽略 ssh 退出码恒返回 True → 会误显示风扇控制；温度仅 hwmon0 一个传感器
7. **SSH 密钥**: `ssh_utils` 不支持密码登录，PC 公钥未装到设备（实测 `Permission denied (publickey,password)`）→ 需一次性写入 authorized_keys
8. **i18n/标签硬编码**: "2.4G (phy0)"、capture spawn 传 "phy0"/"phy1" → 需按设备动态化
9. **扫描结果字段**: 无 `frequency`（用 `mhz`，且为 0）→ 显示频率恒为 0

---

## 7. 未验证项

- 有线客户端管理（wired-clients）、策略路由、LAN IP 修改：代码层面为标准 netifd/UCI，预期可用，**未实测**
- WPA2/WPA3 加密 STA 关联：enc2dat 映射存在，未实测
- `network.wireless.status` Access denied 与 BPi 表现一致（工具已有绕过），未深究 ACL 原因

---

## 8. 决策记录

用户确认：**STA 数量受限（每频段 1 个 / 整机 2 个），不满足多客户端接入需求，暂停后续适配。**
本存档为调研终点记录；如未来重启适配，从第 6 节清单入手。
