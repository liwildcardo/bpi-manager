# BPi VIF Manager

跨平台 GUI 工具，用于管理 Banana Pi BPI-R3 Mini 的无线虚拟客户端（VIF）。支持批量创建 VIF、关联指定 BSSID、DHCP 自动获取 IP、三层隔离、业务流量仿真和无线抓包。

## 硬件要求

- **BPi 设备**: Banana Pi BPI-R3 Mini（MT7986A + MT7976C, WiFi6）
- **主控 PC**: Windows / Linux / macOS，安装 Python 3.10+
- **连接方式**: PC 通过网线连接 BPi 的 LAN 口

## 快速开始

### 1. 主控 PC 部署

```bash
# 克隆项目
git clone git@github.com:liwildcardo/bpi-vif-manager.git
cd bpi-vif-manager

# 安装依赖
uv sync --all-extras

# 启动 GUI
uv run bpi-vif-manager
```

### 2. BPi 首次配置（一次性）

将 `firmware/` 目录下的文件传输到 BPi 并执行：

```bash
scp firmware/*.apk firmware/setup.sh root@192.168.1.1:/tmp/
ssh root@192.168.1.1 "sh /tmp/setup.sh"
```

该脚本会：
- 配置 rpcd 启用 ubus HTTP 端点（`/ubus`）
- 放行 LAN 侧 HTTP 端口（80）
- 离线安装 tcpdump（从 bundled .apk，无需网络）
- 不修改无线/网络配置

### 3. 连接 BPi

1. 启动 GUI 后，在连接栏输入 BPi 地址（默认 `192.168.1.1`）
2. 输入用户名（默认 `root`）和密码（可留空）
3. 点击 **连接**

## 功能说明

### Tab 1: 系统信息

- 查看 BPi 型号、系统版本、内核版本
- 实时监控 CPU 负载、内存使用、存储
- 温度监控（CPU、WiFi 2.4G、WiFi 5G）
- 风扇控制（自动/开启/关闭，仅在检测到 PWM 硬件时显示）

### Tab 2: 扫描 & 创建

- 选择 Radio（2.4G 或 5G）扫描周围 AP
- 查看扫描结果（SSID、BSSID、信道、信号、加密方式）
- 选中 AP 后自动匹配加密方式
- 设置密码和创建数量，批量创建 VIF
- 硬件限制自动检测（每个 Radio 最多 19 个 STA）
- 一键删除所有 VIF

### Tab 3: 虚拟有线客户端

- 在 WAN 口（eth1）上通过 macvlan 批量创建虚拟有线客户端，让路由器把 BPi 识别为多台独立有线终端
- 每个客户端使用独立 MAC（随机本地管理地址）并通过独立 DHCP 获取 IP
- 可选 VLAN ID（1–4094）：按 VLAN 打标分流，便于一根 trunk 线对接多台路由器
- 状态表实时显示 MAC/VLAN/IP/状态（online / offline / disconnect，载波 + IP 双源判定）
- 支持单个删除、全部删除、手动刷新与轮询间隔设置

### 客户端列表（Tab 2 左侧面板）

- 查看所有 VIF 的接口名称、MAC 地址、IP 地址
- 实时状态：online（已关联+有IP）、offline（已关联+无IP）、disconnect（未关联）

### Tab 4: 业务仿真

- 配置仿真参数：时长、各类型间隔
- 四种流量类型（独立启用/禁用）：
  - **Web 浏览**: 访问真实中国网站（baidu、jd、zhihu、bilibili 等）
  - **文件下载**: 从国内 CDN 镜像下载大文件（腾讯云、华为云、阿里云等）
  - **DNS 查询**: 域名解析（nslookup，目标为国内域名）
  - **Ping**: 连接保活/延迟测试（目标为国内 DNS 服务器）
- 每次请求记录成功/失败，显示成功率（如 `12/15 (80%)`）
- 实时流量监控（RX/TX 速率）

### Tab 5: 抓包

- 支持 2.4G 和 5G 双频段同时抓包
- 自定义信道和带宽（HT20/HT40+/80MHz/160MHz）
- 抓包数据通过 SSH 管道实时流式传输到 PC 本地（不占用 BPi 磁盘）
- 文件名自动带时间戳（`capture_2g_26_08_30_15_42_30.pcap`）
- 实时显示抓包状态（包数、大小）

## 使用流程

```
1. 连接 BPi
2. （可选）查看系统信息
3. 选择 Radio → 扫描
4. 选中目标 AP → 输入密码 → 设置数量 → 创建 VIF
5. 等待 VIF 关联 + DHCP（自动，每步有日志）
6. 切换到"客户端"标签页查看状态
7. （可选）切换到"虚拟有线客户端"标签页批量创建虚拟有线客户端
8. （可选）切换到"业务仿真"标签页配置并启动流量仿真
9. （可选）切换到"抓包"标签页进行无线抓包
10. 关闭 GUI 时自动清理 BPi 上所有 VIF 和虚拟有线客户端
```

## VIF 创建流程

每个 VIF 按以下顺序创建（串行，逐个完成）：

1. **创建**: 写入 UCI 配置（wireless + network + firewall）
2. **关联**: 等待无线关联（每500ms检测，最长30秒）
3. **DHCP**: 关联成功后重试 DHCP（3次，每次间隔5秒）
4. **日志**: 每步输出到 Log 面板

VIF 三种状态：
- **online**: 无线关联成功 + DHCP 获取到 IP
- **offline**: 无线关联成功 + DHCP 失败
- **disconnect**: 无线关联失败（超时）

## 抓包技术方案

1. BPi 上创建 monitor 模式虚拟接口
2. 设置目标信道和带宽
3. 启动 `tcpdump -i <mon_iface> -w -`，pcap 数据写到 stdout
4. SSH 管道将 stdout 实时传输到 PC 本地文件
5. 停止时终止 SSH 进程，删除 monitor 接口

Monitor 接口自动继承 AP 信道，也可手动指定不同信道（会导致 AP 无线短暂重启）。

## 对 BPi 的影响

| 操作 | 是否永久 | 退出时清理 |
|------|----------|-----------|
| VIF 配置（UCI） | 否（清理前跨重启保留） | 自动清理 |
| 虚拟有线客户端（`wcl_*` UCI） | 否（清理前跨重启保留，与 VIF 同语义） | 自动清理 |
| WAN 抑制（`network.wan`/`wan6` 临时禁用） | 否（可复原，`wcl_meta` 标记记录被禁接口） | 自动恢复（仅恢复被本工具禁用的接口） |
| 仿真流量进程 | 否 | 自动停止 |
| Policy routing | 否 | 自动清理 |
| Monitor 接口（抓包） | 否 | 自动删除 |
| 风扇控制（sysfs） | 重启后恢复 | 未清理（重启自动恢复） |
| 安装软件包 | — | 不安装（tcpdump 由 setup.sh 从 bundled .apk 离线预装） |

**工具不会在 BPi 上安装任何软件包。退出时自动清理所有 VIF、虚拟有线客户端和抓包接口。工具对系统网络配置的修改都是可复原的临时修改**（例如运行虚拟有线客户端期间临时禁用 `network.wan`/`wan6`，并在 `wcl_meta` 标记节记录被禁接口；删除最后一个客户端、退出清理或下次连接发现无残留时按标记自愈恢复——只恢复被本工具禁用的接口，用户手动禁用的接口保持原状）。注意：`vif_*` / `wcl_*` 与 wan 抑制标记等 UCI 配置**会在 BPi 重启后保留**（与无线 VIF 同语义），直到清理动作执行；正常关闭 GUI 即自动执行清理。

## 技术栈

- Python 3.10+
- PySide6 (Qt6) — 跨平台 GUI
- ubus JSON-RPC — 与 BPi 通信（VIF 管理、系统信息）
- SSH — 系统信息采集、流量生成、抓包流式传输
- tcpdump — BPi 侧无线抓包
- uv — Python 包管理
- ruff / pyright — 代码质量

## 项目结构

```
bpi-vif-manager/
├── src/bpi_vif_manager/
│   ├── main.py                 # 入口点
│   ├── models.py               # 数据模型
│   ├── ubus_client.py          # ubus JSON-RPC 客户端
│   ├── wireless_manager.py     # VIF 生命周期管理
│   ├── wired_manager.py        # 虚拟有线客户端 UCI 管理（wan 抑制标记复原）
│   ├── simulation/
│   │   ├── config.py           # 仿真配置模型
│   │   ├── traffic_gen.py      # 流量生成（SSH）
│   │   └── _ssh.py             # SSH 共享工具
│   ├── capture/
│   │   └── capture_manager.py  # 抓包管理（monitor 接口 + tcpdump）
│   └── gui/
│       ├── main_window.py      # 主窗口（标签页布局）
│       ├── connection_bar.py   # 连接栏
│       ├── system_panel.py     # 系统信息面板
│       ├── scan_panel.py       # 扫描面板
│       ├── client_panel.py     # 客户端状态面板
│       ├── wired_panel.py      # 虚拟有线客户端面板
│       ├── simulation_panel.py # 仿真配置面板
│       ├── capture_panel.py    # 抓包配置面板
│       ├── log_panel.py        # 日志面板
│       ├── workers.py          # QThread 工作线程
│       └── i18n.py             # 国际化（中文/英文）
├── firmware/
│   ├── setup.sh                # BPi 首次配置脚本
│   ├── tcpdump-mini-*.apk      # tcpdump 离线安装包（aarch64）
│   └── libpcap1-*.apk          # libpcap 离线安装包（tcpdump 依赖）
├── tests/                      # 测试用例（pytest）
├── pyproject.toml
└── README.md
```

## 测试

```bash
uv run pytest tests/ -v
uv run ruff check src/ tests/
uv run ruff format --check src/ tests/
```
