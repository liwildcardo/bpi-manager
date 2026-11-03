# BPi VIF Manager 设计文档

## 1. 项目概述

### 1.1 目标
开发一个跨平台 Python GUI 工具，用于管理 Banana Pi BPI-R3 Mini (OpenWrt) 的无线虚拟接口 (VIF)。工具通过 ubus JSON-RPC 与 BPi 通信，创建多个 STA VIF 关联到指定 BSSID，实现多客户端无线接入。

### 1.2 核心需求
- 跨平台 GUI (Windows/Linux/macOS)
- 通过 ubus/UCI RPC 与 BPi 通信
- 创建/删除 VIF (STA 模式)
- 扫描周围无线环境
- 用户手动选择 BSSID 关联
- VIF 通过 DHCP 获取 IP
- VIF 间三层隔离
- VIF 可通过关联的外部 AP 访问 WAN

### 1.3 硬件信息
- **设备**: Banana Pi BPI-R3 Mini
- **SoC**: MediaTek MT7986A (Filogic 830)
- **WiFi**: MT7976C (WiFi6)
  - phy0: 2.4GHz (2x2, HE20/HE40)
  - phy1: 5GHz (3x3, HE80/HE160)
- **RAM**: 2GB DDR4
- **存储**: 8GB eMMC + 128MB NAND
- **系统**: ImmortalWrt 25.12.1 (OpenWrt 分支)

### 1.4 VIF 硬件限制
- 每个 radio 最多 19 个 STA 接口
- 总接口数 ≤ 19（每个 radio）
- **关键限制**: `#channels <= 1`，每个 radio 同一时间只能在一个信道上工作
- 所有 VIF 在同一 radio 上必须关联同信道的 AP

---

## 2. 系统架构

### 2.1 整体架构

```
┌─────────────────────────────────┐
│        PC (Win/Linux/Mac)       │
│  ┌───────────────────────────┐  │
│  │    PySide6 GUI App        │  │
│  │  ┌─────────┐ ┌─────────┐ │  │
│  │  │ 扫描面板 │ │ VIF管理  │ │  │
│  │  └────┬────┘ └────┬────┘ │  │
│  │       └─────┬─────┘      │  │
│  │        ubus_client        │  │
│  │     (HTTP JSON-RPC)       │  │
│  └───────────┬───────────────┘  │
└──────────────┼──────────────────┘
               │ HTTP (port 80)
               ▼
┌─────────────────────────────────┐
│       BPi R3 Mini (ImmortalWrt) │
│  ┌───────────────────────────┐  │
│  │   uhttpd + rpcd           │  │
│  │   ┌───────────────────┐   │  │
│  │   │ ubus (JSON-RPC)   │   │  │
│  │   ├───────────────────┤   │  │
│  │   │ uci (wireless)    │   │  │
│  │   │ wpa_supplicant    │   │  │
│  │   │ network.wireless  │   │  │
│  │   │ iwinfo            │   │  │
│  │   └───────────────────┘   │  │
│  └───────────────────────────┘  │
│  phy0 (2.4G)     phy1 (5G)     │
│  wlan0..wlanN    wlanN+1..wlanM │
└─────────────────────────────────┘
```

### 2.2 核心模块

1. **ubus_client**: Python 封装的 ubus JSON-RPC 客户端
2. **wireless_manager**: VIF 生命周期管理
3. **gui**: PySide6 界面层

### 2.3 通信协议

- **协议**: HTTP JSON-RPC 2.0
- **端点**: `http://<bpi_ip>/ubus`
- **认证**: `session.login` (username/password)
- **超时**: 30 秒（rpcd 默认）

---

## 3. ubus 通信层

### 3.1 认证流程

```
GUI → POST /ubus {"method":"session.login","params":{"username":"root","password":"<pwd>"}}
← {"result":[0,{"ubus_rpc_session":"<token>"}]}
GUI → 后续请求携带 ubus_rpc_session
```

### 3.2 核心 ubus 调用映射

| GUI 操作 | ubus 调用 | 说明 |
|----------|----------|------|
| 获取无线状态 | `network.wireless.status` | 返回所有 radio 和 iface 状态 |
| 扫描 AP | `iwinfo <dev> scan` | 异步扫描，返回 AP 列表 |
| 添加 VIF | `uci.add` | 添加 wifi-iface 配置节 |
| 删除 VIF | `uci.delete` | 删除 wifi-iface 配置节 |
| 应用配置 | `uci.commit` + `network.wireless.reconf` | 提交并重新配置无线 |
| 关联状态 | `wpa_supplicant.iface_status` | 查看关联和 IP 状态 |
| 设备信息 | `iwinfo.<dev> info` | 查看接口详细信息 |

### 3.3 Python 类设计

```python
class UbusClient:
    """ubus JSON-RPC 客户端"""

    def __init__(self, host: str, port: int = 80):
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}/ubus"
        self.session_token: str | None = None
        self._request_id = 0

    def login(self, username: str, password: str) -> bool:
        """认证并获取 session token"""
        ...

    def call(self, obj: str, method: str, params: dict | None = None) -> dict:
        """通用 ubus 调用"""
        ...

    def uci_get(self, config: str, section: str, option: str | None = None) -> Any:
        """获取 UCI 配置"""
        ...

    def uci_set(self, config: str, section: str, values: dict) -> bool:
        """设置 UCI 配置"""
        ...

    def uci_add(self, config: str, type: str, name: str, values: dict) -> str:
        """添加 UCI 配置节"""
        ...

    def uci_delete(self, config: str, section: str, option: str | None = None) -> bool:
        """删除 UCI 配置节或选项"""
        ...

    def uci_commit(self, config: str) -> bool:
        """提交 UCI 配置变更"""
        ...
```

---

## 4. VIF 管理模块

### 4.1 VIF 生命周期

```
创建 VIF → 配置 STA 模式 → 扫描 → 用户选择 BSSID → 关联 → DHCP 获取 IP → 就绪
                                                              ↓
                                                         删除/断开
```

### 4.2 UCI 配置结构

每个 VIF 在 `/etc/config/wireless` 中生成如下配置：

```
config wifi-iface 'vif_0'
    option device 'radio0'          # phy0 (2.4G) 或 phy1 (5G)
    option mode 'sta'               # STA 模式
    option network 'vif0_net'       # 独立网络接口
    option ssid '<target_ssid>'     # 目标 SSID
    option bssid '<target_bssid>'   # 目标 BSSID (可选，精确关联)
    option encryption 'sae-mixed'   # 加密方式
    option key '<password>'         # 密码
    option disabled '0'             # 启用
    option macaddr '02:xx:xx:xx:xx:xx'  # 随机 MAC 地址
```

### 4.3 Network 接口配置

每个 VIF 绑定独立的 OpenWrt network 接口 (`/etc/config/network`):

```
config interface 'vif0_net'
    option proto 'dhcp'
    option device '<vif_interface_name>'
```

### 4.4 Firewall Zone 配置

L3 隔离通过独立 firewall zone 实现 (`/etc/config/firewall`):

```
config zone 'vif0_zone'
    option name 'vif0'
    option network 'vif0_net'
    option input 'REJECT'
    option output 'ACCEPT'
    option forward 'REJECT'

config forwarding 'vif0_wan'
    option src 'vif0'
    option dest 'wan'
```

**隔离规则**:
- 每个 VIF zone 默认拒绝 input 和 forward
- 仅允许 VIF → WAN 的转发
- VIF 之间无法互访

### 4.5 流量路径

```
VIF (BPi) → 关联 BSSID (外部 AP) → 外部 AP NAT → 外部路由器 WAN → Internet
```

BPi 仅作为多客户端角色，不做 NAT 或路由。

---

## 5. GUI 设计

### 5.1 主窗口布局

```
┌─────────────────────────────────────────────────────────┐
│  连接栏: [BPi地址: 192.168.1.1] [密码: ****] [连接/断开] │
│  状态: ● 已连接 (phy0: 2.4G | phy1: 5G)                │
├──────────────────────┬──────────────────────────────────┤
│                      │                                    │
│   VIF 管理面板       │     扫描 & 关联面板                │
│                      │                                    │
│  ┌─────────────────┐ │  ┌──────────────────────────────┐ │
│  │ VIF-0 (2.4G)    │ │  │ 选择 Radio: [phy0 2.4G ▼]   │ │
│  │  BSSID: xx:xx.. │ │  │ [扫描]                       │ │
│  │  IP: 192.168.x  │ │  ├──────────────────────────────┤ │
│  │  状态: 已关联   │ │  │ SSID    BSSID   信道  信号   │ │
│  │  [断开] [删除]  │ │  │ Home   AA:BB..  6    -45dBm │ │
│  ├─────────────────┤ │  │ Office CC:DD..  36   -62dBm │ │
│  │ VIF-1 (5G)      │ │  │ ...    ...     ...  ...     │ │
│  │  ...            │ │  ├──────────────────────────────┤ │
│  └─────────────────┘ │  │ 选择 AP 后:                  │ │
│                      │  │ 加密: [WPA3-SAE ▼]           │ │
│  [+ 添加新 VIF]     │  │ 密码: [********]              │ │
│                      │  │ [关联]                        │ │
│                      │  └──────────────────────────────┘ │
├──────────────────────┴──────────────────────────────────┤
│  日志面板: [VIF-0 关联成功, IP: 192.168.1.100]          │
└─────────────────────────────────────────────────────────┘
```

### 5.2 功能区域

1. **连接栏**
   - BPi IP 地址输入（默认 192.168.1.1）
   - root 密码输入
   - 连接/断开按钮
   - 连接状态指示灯

2. **VIF 管理面板** (左侧)
   - VIF 列表（QListWidget 或 QTableWidget）
   - 每个 VIF 显示：编号、Radio、BSSID、SSID、IP、状态
   - 操作按钮：断开、删除
   - "添加新 VIF" 按钮

3. **扫描 & 关联面板** (右侧)
   - Radio 选择下拉框（phy0 2.4G / phy1 5G）
   - 扫描按钮
   - 扫描结果表格（QTableWidget）
     - 列：SSID、BSSID、信道、信号强度、加密方式
     - 支持排序
   - 关联配置区：加密方式、密码输入
   - 关联按钮

4. **日志面板** (底部)
   - 操作日志输出（QTextEdit，只读）
   - 时间戳 + 消息级别 + 内容

### 5.3 技术细节

- **线程模型**: 所有网络调用在 QThread 中执行，通过 Signal 更新 UI
- **状态刷新**: 定时器每 5 秒轮询 VIF 状态
- **错误处理**: 网络超时、认证失败、ubus 错误的友好提示
- **主题**: 支持暗色/亮色主题切换

### 5.4 错误处理策略

| 错误场景 | 处理方式 |
|----------|----------|
| BPi 连接失败 | 提示网络错误，允许重试 |
| 认证失败 | 提示密码错误，清空密码框 |
| 扫描超时 | 提示超时，允许重试 |
| VIF 关联失败 | 显示失败原因（密码错误/信号弱/信道不匹配），保留配置允许重试 |
| VIF 删除失败 | 提示错误，建议手动清理 |
| ubus 调用超时 | 自动重试 1 次，仍失败则提示 |
| 会话过期 | 自动重新认证 |

### 5.5 并发控制

- 同一时间只允许一个 VIF 操作（创建/删除/关联）进行
- 操作期间禁用相关按钮，显示进度指示
- 扫描操作与 VIF 操作互不阻塞（不同 QThread）

---

## 6. 项目结构

```
bpi-vif-manager/
├── pyproject.toml              # 项目配置 (uv/ruff)
├── src/
│   └── bpi_vif_manager/
│       ├── __init__.py
│       ├── main.py             # 入口点
│       ├── ubus_client.py      # ubus JSON-RPC 客户端
│       ├── wireless_manager.py # VIF 管理逻辑
│       ├── models.py           # 数据模型 (VIF, AP, Radio)
│       └── gui/
│           ├── __init__.py
│           ├── main_window.py  # 主窗口
│           ├── scan_panel.py   # 扫描面板
│           ├── vif_panel.py    # VIF 管理面板
│           ├── log_panel.py    # 日志面板
│           └── workers.py      # QThread 工作线程
├── firmware/
│   ├── setup.sh                # BPi 配置脚本
│   └── build_firmware.sh       # 固件构建脚本
├── docs/
│   └── superpowers/specs/
│       └── 2026-09-26-bpi-vif-manager-design.md
└── tests/
    ├── test_ubus_client.py
    └── test_wireless_manager.py
```

---

## 7. 固件打包与部署

### 7.1 部署方案

| 方案 | 描述 | 适用场景 |
|------|------|----------|
| 脚本配置 | `setup.sh` 在 BPi 上执行配置 | 少量设备，已有固件 |
| 自定义固件 | ImageBuilder 构建预配置固件 | 批量部署，全新设备 |
| Sysupgrade 包 | 导出配置迁移 | 同型号设备迁移 |

### 7.2 自定义固件构建

基于 ImmortalWrt 25.12.1 ImageBuilder：

1. 使用官方 ImageBuilder 或 `firmware-mod-kit`
2. 预配置 `rpcd`（root 密码）
3. 预配置 `uhttpd`（启用 ubus 端点）
4. 预配置防火墙规则（放行 LAN HTTP）
5. 不修改内核或驱动
6. 输出 `.img` 固件文件

### 7.3 setup.sh 脚本

```bash
#!/bin/sh
# BPi VIF Manager 配置脚本

# 设置 root 密码
passwd root

# 确保 uhttpd 启用 ubus 端点
uci set uhttpd.main.ubus_prefix='/ubus'
uci commit uhttpd

# 放行 LAN HTTP 访问
uci add firewall rule
uci set firewall.@rule[-1].name='Allow-HTTP-LAN'
uci set firewall.@rule[-1].src='lan'
uci set firewall.@rule[-1].dest_port='80'
uci set firewall.@rule[-1].proto='tcp'
uci set firewall.@rule[-1].target='ACCEPT'
uci commit firewall

# 重启服务
/etc/init.d/uhttpd restart
/etc/init.d/firewall restart

echo "BPi VIF Manager 配置完成"
```

---

## 8. 软配置原则

所有硬件相关配置均为软配置，无硬编码：

| 配置项 | 存储位置 | 说明 |
|--------|----------|------|
| BPi IP 地址 | GUI 输入 | 用户在连接栏输入 |
| root 密码 | GUI 输入 | 每次连接时输入，不持久化 |
| 无线信道 | UCI 配置 | 通过 radio 配置动态设置 |
| VIF 参数 | UCI 配置 | 通过 GUI 动态创建 |
| MAC 地址 | UCI 配置 | 自动生成随机 MAC |
| Firewall 规则 | UCI 配置 | 每个 VIF 自动创建对应 zone |

---

## 9. 技术栈

- **语言**: Python 3.10+
- **GUI**: PySide6 (Qt6)
- **包管理**: uv
- **Lint/Format**: ruff, pyright
- **测试**: pytest
- **目标系统**: ImmortalWrt 25.12.1 (OpenWrt)
- **通信协议**: ubus JSON-RPC over HTTP

---

## 10. 限制与约束

1. **单信道限制**: 每个 radio 只能在一个信道上工作，VIF 只能关联同信道 AP
2. **接口数量**: 理论上限 19 STA/radio，实际受硬件性能限制
3. **ubus 认证**: 依赖 rpcd，需确保 BPi 已设置 root 密码
4. **网络延迟**: ubus over HTTP 有一定延迟，不适合高频操作
5. **并发限制**: rpcd 默认超时 30 秒，长时间操作需注意
