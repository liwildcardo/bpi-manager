# 抓包模块设计文档

## 1. 概述

### 1.1 目标
在 BPi VIF Manager 中新增抓包功能，通过 BPi 的无线接口在指定频段和信道上捕获无线数据包，实时流式传输到主控 PC 保存为 pcap 文件。

### 1.2 约束
- BPi 磁盘空间有限（eMMC 370MB 可用），不在 BPi 本地保存抓包文件
- 数据通过 SSH 管道实时传输到 PC
- tcpdump 通过 setup.sh 预装到 BPi
- 双 Radio 独立抓包，互不干扰

---

## 2. 技术方案

### 2.1 抓包原理

```
PC (PySide6 GUI)                    BPi R3 Mini
┌──────────────┐    SSH stdin/    ┌──────────────────┐
│              │    stdout pipe   │                  │
│  CapturePanel│ ←────────────── │ tcpdump -i monN  │
│  保存 .pcap  │                 │     -w -         │
│              │                 │  (写到 stdout)    │
└──────────────┘                 └──────────────────┘
```

1. BPi 上创建 monitor 模式虚拟接口
2. 设置目标信道和带宽
3. 启动 `tcpdump -i <mon_iface> -w -`，pcap 数据写到 stdout
4. SSH 管道将 stdout 实时传输到 PC
5. PC 侧写入本地 .pcap 文件
6. 停止时终止 SSH 进程，删除 monitor 接口

### 2.2 BPi 侧操作

```bash
# 1. 创建 monitor 接口
iw phy phy0 interface add mon0 type monitor
ip link set mon0 up

# 2. 设置信道
iw dev mon0 set channel 6 HT20      # 2.4G
iw dev mon0 set channel 36 HE80     # 5G

# 3. 抓包（流式输出到 stdout）
tcpdump -i mon0 -w -

# 4. 停止后清理
iw dev mon0 del
```

### 2.3 PC 侧操作

```python
# 通过 SSH 管道抓包并保存到本地
import subprocess

proc = subprocess.Popen(
    ["ssh", "root@192.168.1.1", "tcpdump -i mon0 -w -"],
    stdout=subprocess.PIPE,
)
with open("capture.pcap", "wb") as f:
    for chunk in iter(lambda: proc.stdout.read(4096), b""):
        f.write(chunk)
```

### 2.4 双 Radio 支持

| Radio | phy | Monitor 接口 | 频段 |
|-------|-----|-------------|------|
| phy0 | 2.4G | mon0 | 2.4GHz |
| phy1 | 5G | mon1 | 5GHz |

两个 Radio 可同时抓包，各自独立的 monitor 接口和 SSH 进程。

---

## 3. GUI 设计

### 3.1 抓包面板

```
┌─ 抓包配置 ────────────────────────────────────────┐
│  接口选择:                                         │
│    ☑ 2.4G (phy0)   信道: [6 ▼]   带宽: [HT20 ▼]  │
│    ☑ 5G (phy1)     信道: [36 ▼]  带宽: [HE80 ▼]   │
│                                                    │
│  保存路径: [/Users/user/capture.pcap] [选择...]    │
│                                                    │
│  [开始抓包]  [停止抓包]                             │
├────────────────────────────────────────────────────┤
│  抓包状态                                          │
│  2.4G (mon0): 抓包中... 1,234 包 (1.2 MB)         │
│  5G (mon1):   已停止     567 包 (0.8 MB)           │
│  持续时间: 00:02:34                                │
└────────────────────────────────────────────────────┘
```

### 3.2 信道选项

2.4G 信道：1-13（中国）
5G 信道：36, 40, 44, 48, 149, 153, 157, 161, 165

带宽选项：HT20, HT40, HE20, HE40, HE80, HE160

### 3.3 文件保存

- 用户通过文件选择对话框指定保存路径
- 每个 Radio 独立的文件（如 `capture_2g.pcap`, `capture_5g.pcap`）
- 文件保存在 PC 本地，不占用 BPi 空间

---

## 4. 文件结构

```
src/bpi_vif_manager/
├── capture/
│   ├── __init__.py
│   └── capture_manager.py    # CaptureManager: monitor 接口管理 + SSH 抓包
├── gui/
│   └── capture_panel.py      # CapturePanel: 抓包 GUI Tab
├── gui/
│   └── i18n.py               # 新增抓包相关 i18n 键
├── gui/
│   └── main_window.py        # 新增抓包 Tab
firmware/
└── setup.sh                  # 新增 apk add tcpdump
```

---

## 5. CaptureManager 接口

```python
class CaptureManager:
    def __init__(self, host: str, username: str = "root"): ...

    def create_monitor_iface(self, phy: str, iface_name: str) -> bool:
        """创建 monitor 模式接口"""

    def set_channel(self, iface: str, channel: int, bandwidth: str) -> bool:
        """设置信道和带宽"""

    def start_capture(self, iface: str, local_path: str) -> subprocess.Popen:
        """启动抓包，返回 SSH 进程句柄"""

    def stop_capture(self, proc: subprocess.Popen) -> None:
        """停止抓包"""

    def delete_monitor_iface(self, iface: str) -> None:
        """删除 monitor 接口"""

    def get_capture_stats(self, proc: subprocess.Popen) -> dict:
        """获取抓包统计（包数、字节数）"""
```

---

## 6. 实现优先级

1. CaptureManager 核心（创建 monitor、设置信道、启停抓包）
2. CapturePanel GUI
3. MainWindow 集成
4. 双 Radio 同时抓包支持
5. 实时状态更新
