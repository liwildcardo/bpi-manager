# Packet Capture Module Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add wireless packet capture via BPi monitor interfaces, streaming pcap data to PC over SSH.

**Architecture:** Create monitor mode interfaces on BPi radios, set channel/bandwidth, run `tcpdump -w -` and pipe stdout over SSH to local pcap file. Dual radio support with independent capture streams.

**Tech Stack:** Python 3.10+, PySide6, SSH (subprocess), tcpdump on BPi, iw for monitor/channel control

**Spec:** `docs/superpowers/specs/2026-09-26-capture-module-design.md`

## Global Constraints

- No data written to BPi disk — all capture streamed to PC via SSH pipe
- tcpdump pre-installed via `firmware/setup.sh`
- Dual radio independent capture (mon0 for 2.4G, mon1 for 5G)
- ruff check + format clean
- All SSH via shared `_ssh.py` helper

---

## File Structure

```
src/bpi_vif_manager/
├── capture/
│   ├── __init__.py
│   └── capture_manager.py   # CaptureManager: monitor iface + SSH capture
├── gui/
│   ├── capture_panel.py     # CapturePanel widget
│   ├── i18n.py              # MODIFY: add capture i18n keys
│   └── main_window.py       # MODIFY: add capture tab
├── gui/workers.py           # MODIFY: add CaptureWorker
firmware/
└── setup.sh                 # MODIFY: add tcpdump install
```

---

### Task 1: setup.sh — Add tcpdump

**Files:**
- Modify: `firmware/setup.sh`

- [ ] **Step 1: Add tcpdump install to setup.sh**

Add before the final `echo`:

```bash
# Install tcpdump for packet capture
echo "Installing tcpdump..."
apk add tcpdump 2>/dev/null || echo "Warning: tcpdump install failed (no internet?)"
```

- [ ] **Step 2: Commit**

```bash
git add firmware/setup.sh && git commit -m "feat: add tcpdump installation to BPi setup script"
```

Work from: /Users/yifan/projects/bpi-vif-manager
Note: use `~/.local/bin/uv` for uv commands.

---

### Task 2: CaptureManager

**Files:**
- Create: `src/bpi_vif_manager/capture/__init__.py`
- Create: `src/bpi_vif_manager/capture/capture_manager.py`

**Interfaces:**
- Produces: `CaptureManager` with `create_monitor()`, `set_channel()`, `start_capture()`, `stop_capture()`, `delete_monitor()`

- [ ] **Step 1: Implement capture_manager.py**

```python
# src/bpi_vif_manager/capture/capture_manager.py
"""Wireless packet capture via BPi monitor interfaces."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from bpi_vif_manager.simulation._ssh import ssh_exec


@dataclass
class CaptureSession:
    """Active capture session state."""
    iface: str          # monitor interface name (mon0, mon1)
    phy: str            # phy name (phy0, phy1)
    channel: int
    bandwidth: str
    process: subprocess.Popen | None = None
    local_path: str = ""


class CaptureManager:
    """Manage wireless packet capture on BPi."""

    def __init__(self, host: str, username: str = "root"):
        self._host = host
        self._username = username

    def _ssh_exec(self, cmd: str, timeout: int = 15) -> subprocess.CompletedProcess:
        return ssh_exec(self._host, self._username, cmd, timeout=timeout)

    def create_monitor(self, phy: str, iface_name: str) -> bool:
        """Create a monitor mode interface on the given phy."""
        try:
            result = self._ssh_exec(f"iw phy {phy} interface add {iface_name} type monitor")
            if result.returncode != 0:
                return False
            result = self._ssh_exec(f"ip link set {iface_name} up")
            return result.returncode == 0
        except Exception:
            return False

    def set_channel(self, iface: str, channel: int, bandwidth: str) -> bool:
        """Set channel and bandwidth on a monitor interface."""
        try:
            result = self._ssh_exec(f"iw dev {iface} set channel {channel} {bandwidth}")
            return result.returncode == 0
        except Exception:
            return False

    def start_capture(self, iface: str, local_path: str) -> subprocess.Popen | None:
        """Start tcpdump on BPi, streaming pcap to local file via SSH pipe."""
        try:
            proc = subprocess.Popen(
                [
                    "ssh",
                    "-o", "StrictHostKeyChecking=no",
                    "-o", "ConnectTimeout=5",
                    f"{self._username}@{self._host}",
                    f"tcpdump -i {iface} -w -",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            return proc
        except Exception:
            return None

    def stop_capture(self, proc: subprocess.Popen | None) -> None:
        """Stop an active capture process."""
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def delete_monitor(self, iface: str) -> None:
        """Delete a monitor interface."""
        try:
            self._ssh_exec(f"iw dev {iface} del")
        except Exception:
            pass
```

- [ ] **Step 2: Commit**

```bash
git add src/bpi_vif_manager/capture/ && git commit -m "feat: add CaptureManager for wireless packet capture"
```

---

### Task 3: CapturePanel GUI

**Files:**
- Create: `src/bpi_vif_manager/gui/capture_panel.py`
- Modify: `src/bpi_vif_manager/gui/i18n.py`

**Interfaces:**
- Produces: `CapturePanel` with `start_capture_requested`, `stop_capture_requested` signals

- [ ] **Step 1: Add i18n keys**

```python
    # CapturePanel
    "tab_capture": {"en": "Capture", "zh": "抓包"},
    "cap_config": {"en": "Capture Config", "zh": "抓包配置"},
    "cap_interface": {"en": "Interface", "zh": "接口"},
    "cap_2g": {"en": "2.4G (phy0)", "zh": "2.4G (phy0)"},
    "cap_5g": {"en": "5G (phy1)", "zh": "5G (phy1)"},
    "cap_channel": {"en": "Channel", "zh": "信道"},
    "cap_bandwidth": {"en": "Bandwidth", "zh": "带宽"},
    "cap_save_path": {"en": "Save Path", "zh": "保存路径"},
    "cap_browse": {"en": "Browse...", "zh": "浏览..."},
    "cap_start": {"en": "Start Capture", "zh": "开始抓包"},
    "cap_stop": {"en": "Stop Capture", "zh": "停止抓包"},
    "cap_status": {"en": "Capture Status", "zh": "抓包状态"},
    "cap_col_iface": {"en": "Interface", "zh": "接口"},
    "cap_col_state": {"en": "State", "zh": "状态"},
    "cap_col_channel": {"en": "Channel", "zh": "信道"},
    "cap_col_packets": {"en": "Packets", "zh": "包数"},
    "cap_col_size": {"en": "Size", "zh": "大小"},
    "cap_capturing": {"en": "Capturing", "zh": "抓包中"},
    "cap_stopped": {"en": "Stopped", "zh": "已停止"},
    "cap_idle": {"en": "Idle", "zh": "空闲"},
```

- [ ] **Step 2: Implement capture_panel.py**

Layout:
- Config section: checkboxes for 2.4G/5G, channel spinbox, bandwidth combo, save path
- Buttons: Start/Stop
- Status table: Interface, State, Channel, Packets, Size

Signals:
- `start_capture_requested = Signal(dict)` — config dict with phy/channel/bandwidth/path
- `stop_capture_requested = Signal(str)` — iface name to stop

- [ ] **Step 3: Commit**

```bash
git add src/bpi_vif_manager/gui/capture_panel.py src/bpi_vif_manager/gui/i18n.py
git commit -m "feat: add CapturePanel GUI for wireless packet capture"
```

---

### Task 4: CaptureWorker + MainWindow Integration

**Files:**
- Modify: `src/bpi_vif_manager/gui/workers.py`
- Modify: `src/bpi_vif_manager/gui/main_window.py`

- [ ] **Step 1: Add CaptureWorker to workers.py**

```python
class CaptureWorker(QThread):
    """Run packet capture streaming pcap to local file."""
    
    log = Signal(str, str)
    stats_update = Signal(str, int, int)  # iface, packets, bytes
    completed = Signal(str)  # iface

    def __init__(self, capture_mgr, iface, phy, channel, bandwidth, local_path, parent=None):
        super().__init__(parent)
        self.capture_mgr = capture_mgr
        self.iface = iface
        self.phy = phy
        self.channel = channel
        self.bandwidth = bandwidth
        self.local_path = local_path
        self._cancelled = False
        self._proc = None

    def cancel(self):
        self._cancelled = True
        if self._proc:
            self.capture_mgr.stop_capture(self._proc)

    def run(self):
        # 1. Create monitor interface
        if not self.capture_mgr.create_monitor(self.phy, self.iface):
            self.log.emit(f"Failed to create monitor interface {self.iface}", "ERROR")
            return

        # 2. Set channel
        if not self.capture_mgr.set_channel(self.iface, self.channel, self.bandwidth):
            self.log.emit(f"Failed to set channel {self.channel} {self.bandwidth}", "ERROR")
            self.capture_mgr.delete_monitor(self.iface)
            return

        self.log.emit(f"Started capture on {self.iface} ch{self.channel} {self.bandwidth}", "INFO")

        # 3. Start capture with stdout piped to local file
        self._proc = self.capture_mgr.start_capture(self.iface, self.local_path)
        if self._proc is None or self._proc.stdout is None:
            self.log.emit("Failed to start tcpdump", "ERROR")
            self.capture_mgr.delete_monitor(self.iface)
            return

        # 4. Stream data to local file
        packets = 0
        total_bytes = 0
        with open(self.local_path, "wb") as f:
            while not self._cancelled:
                chunk = self._proc.stdout.read(4096)
                if not chunk:
                    break
                f.write(chunk)
                total_bytes += len(chunk)
                # Approximate packet count (pcap header ~24 bytes per packet)
                packets = max(packets, total_bytes // 100)
                self.stats_update.emit(self.iface, packets, total_bytes)

        # 5. Cleanup
        self.capture_mgr.stop_capture(self._proc)
        self.capture_mgr.delete_monitor(self.iface)
        self.log.emit(f"Capture stopped on {self.iface}. {packets} packets, {total_bytes} bytes.", "INFO")
        self.completed.emit(self.iface)
```

- [ ] **Step 2: Add capture tab to MainWindow**

- Import `CapturePanel`, `CaptureManager`, `CaptureWorker`
- Add `CapturePanel` as new tab
- Connect start/stop signals
- Implement `_on_start_capture` and `_on_stop_capture`
- Update `_on_language_changed` for capture tab

- [ ] **Step 3: Commit**

```bash
git commit -m "feat: add CaptureWorker and integrate capture tab into main window"
```

---

### Task 5: Integration Test

- [ ] **Step 1: Install tcpdump on BPi**

```bash
ssh root@192.168.1.1 "apk add tcpdump"
```

- [ ] **Step 2: Test monitor interface creation**

```bash
ssh root@192.168.1.1 "iw phy phy0 interface add mon0 type monitor && ip link set mon0 up && iw dev mon0 set channel 6 HT20 && iw dev mon0 info && iw dev mon0 del"
```

- [ ] **Step 3: Test SSH pipe capture**

```bash
ssh root@192.168.1.1 "iw phy phy0 interface add mon0 type monitor && ip link set mon0 up && iw dev mon0 set channel 6 HT20"
timeout 5 ssh root@192.168.1.1 "tcpdump -i mon0 -w - -c 5" > /tmp/test.pcap 2>/dev/null
ls -la /tmp/test.pcap
ssh root@192.168.1.1 "iw dev mon0 del"
```

- [ ] **Step 4: Launch GUI, test capture tab**

- [ ] **Step 5: Commit any fixes**

```bash
git commit -m "fix: integration test fixes for capture module"
```
