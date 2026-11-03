# BPi VIF Manager v2 — 业务仿真 + 可复用性 设计文档

## 1. 概述

### 1.1 目标
在现有 BPi VIF Manager 基础上新增两个能力：
1. **业务仿真模块**：让创建的 VIF 模拟真实无线客户端的流量行为
2. **可复用性改进**：使工具可用于不同型号的 OpenWrt 设备

### 1.2 设计原则
- 所有硬件相关配置通过自动检测或软配置
- 通过 SSH + policy routing 在 BPi 上执行流量生成
- 用户控制仿真时长和每 VIF 带宽

---

## 2. 业务仿真模块

### 2.1 流量类型

| 类型 | 工具 | 绑定方式 | 带宽控制 | 场景 |
|------|------|----------|----------|------|
| HTTP 下载 | `curl --interface <vif> --limit-rate <rate>` | `--interface` | `--limit-rate 1M` 等 | 网页浏览、视频流 |
| HTTP 请求 | `curl --interface <vif> -o /dev/null -s -w '%{http_code}'` | `--interface` | 请求频率 | API 调用 |
| DNS 查询 | `nslookup <domain> <dns_server>` | 经 VIF 路由 | 查询间隔 | 域名解析 |
| IPTV 组播 | `igmpproxy` + `nc -u` 接收 | 组播路由 | 流码率 | IPTV 视频 |
| Ping 保活 | `ping -I <vif> -i <interval> <target>` | `-I` | 包间隔 | 连接保活 |

### 2.2 BPi 侧前置依赖

需要安装的包（通过 `apk add`）：
- `curl`：HTTP 流量生成（支持 `--limit-rate` 和 `--interface`）
- `igmpproxy`：IGMP 组播代理

已有工具：
- `wget`、`ping`、`nslookup`、`nc`、`ip`、`nft`

### 2.3 Policy Routing

每个 VIF 需要配置源路由，确保流量从正确接口发出：

```bash
# 为 VIF 配置 policy routing
ip rule add from <vif_ip> table <table_id>
ip route add default via <gateway> dev <vif_iface> table <table_id>
```

创建 VIF 时自动配置，删除 VIF 时自动清理。

### 2.4 仿真配置参数

```python
@dataclass
class SimulationConfig:
    http_server: str        # 用户自备 HTTP 服务器 IP:Port
    dns_server: str         # DNS 服务器 (默认 "8.8.8.8")
    duration_minutes: int   # 仿真时长（分钟）
    bandwidth_mbps: float   # 每 VIF 带宽上限 (Mbps)
    enable_http: bool       # 启用 HTTP 流量
    enable_ping: bool       # 启用 Ping 流量
    enable_dns: bool        # 启用 DNS 查询
    enable_iptv: bool       # 启用 IPTV 组播
    iptv_group: str         # IPTV 组播组地址 (如 "239.1.1.1")
    ping_target: str        # Ping 目标 (默认网关)
```

### 2.5 流量生成流程

每个 VIF 的仿真流程：

1. **配置 policy routing**（如果未配置）
2. **启动流量进程**：
   - HTTP: `curl --interface <vif> --limit-rate <rate> -o /dev/null http://<server>/<file> &`
   - Ping: `ping -I <vif> -i 1 <target> &`
   - DNS: `while true; do nslookup <random_domain> <dns_server>; sleep 5; done &`
   - IPTV: `nc -u -l <multicast_port> > /dev/null &` + `igmpproxy` 配置
3. **定时停止**：仿真时长到期后 kill 所有流量进程

### 2.6 IGMP Proxy 配置

BPi 上的 `/etc/igmpproxy.conf`：

```
phylist phy1-sta0 phy1-sta1 ...

# Upstream (WAN side)
quickleave
phyint wan upstream
altnet 0.0.0.0/0

# Downstream (VIF interfaces)
phyint phy1-sta0 downstream
phyint phy1-sta1 downstream
...
```

通过 UCI 或直接写配置文件，GUI 自动完成。

### 2.7 GUI 设计

新增 Tab 4 "业务仿真"：

```
┌─────────────────────────────────────────────────────┐
│  仿真配置                                            │
│  HTTP 服务器: [___________:____]  DNS: [8.8.8.8]     │
│  时长: [___] 分钟   带宽: [___] Mbps/VIF             │
│                                                      │
│  流量类型: ☑ HTTP  ☑ Ping  ☑ DNS  ☐ IPTV            │
│  IPTV 组播组: [___________]  Ping 目标: [___________] │
│                                                      │
│  [开始仿真]  [停止仿真]                               │
├─────────────────────────────────────────────────────┤
│  仿真状态                                            │
│  VIF-0: HTTP 运行中  1.2MB/s  Ping: 15ms            │
│  VIF-1: HTTP 运行中  0.8MB/s  DNS: 3次/min          │
│  VIF-2: 离线                                         │
│  ...                                                 │
└─────────────────────────────────────────────────────┘
```

### 2.8 状态监控

仿真运行时，定期（每5秒）查询每个 VIF 的流量统计：
- 通过 SSH 执行 `cat /proc/net/dev | grep <vif_iface>` 获取字节数
- 计算速率（bytes/s）
- 显示在 GUI 的仿真状态表格中

---

## 3. 可复用性改进

### 3.1 max_stas 动态检测

从 `iw list` 输出中解析：

```
valid interface combinations:
     * #{ managed } <= 19, ...
```

解析 `#{ managed } <= N` 中的 N 作为 max_stas。

**实现**：`WirelessManager.get_max_stas()` 方法，通过 ubus 调用 `iw list` 或 SSH 解析。

### 3.2 风扇控制可选

- 启动时检测 `/sys/class/hwmon/hwmon*/pwm1_enable` 是否存在
- 不存在则隐藏风扇控制 UI
- 存在则显示并读取当前状态

### 3.3 SSH 用户名可配置

- GUI 连接栏增加可选的"用户名"输入框（默认 `root`）
- SSH 命令使用配置的用户名
- ubus 登录使用配置的用户名

### 3.4 连接栏最终设计

```
[BPi 地址: 192.168.1.1] [用户名: root] [密码: ****] [连接/断开]  语言: [English ▼]
```

---

## 4. 文件结构变更

```
src/bpi_vif_manager/
├── simulation/
│   ├── __init__.py
│   ├── config.py           # SimulationConfig 数据类
│   ├── traffic_gen.py      # 流量生成逻辑（SSH 命令封装）
│   └── igmp_config.py      # IGMP proxy 配置
├── gui/
│   ├── simulation_panel.py # 仿真配置 + 状态 Tab
│   └── ...existing...
├── wireless_manager.py     # 新增 get_max_stas(), policy routing
└── connection_bar.py       # 新增用户名输入框
```

---

## 5. 实现优先级

1. 可复用性改进（小改动，高价值）
2. 仿真核心：HTTP + Ping + DNS 流量
3. 仿真 GUI 面板
4. IPTV 组播支持
5. 流量状态监控
