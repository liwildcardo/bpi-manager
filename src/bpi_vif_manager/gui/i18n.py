"""Internationalization support for BPi VIF Manager UI."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget


def _config_path() -> Path:
    return Path.home() / ".bpi-vif-manager.json"


def _load_saved_language() -> str:
    """Load saved language from config file."""
    try:
        with open(_config_path()) as f:
            data = json.load(f)
            lang = data.get("language", "en")
            return lang if lang in ("en", "zh") else "en"
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        return "en"


def _save_language(lang: str) -> None:
    """Save language to config file."""
    try:
        data = {}
        try:
            with open(_config_path()) as f:
                data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        data["language"] = lang
        with open(_config_path(), "w") as f:
            json.dump(data, f)
    except OSError:
        pass


# Current language (loaded from config on startup)
_current_lang = _load_saved_language()

# Technical terms that stay in English even in Chinese mode
_TECHNICAL_TERMS = frozenset(
    {
        "SSID",
        "BSSID",
        "VIF",
        "Radio",
        "Encryption",
        "DHCP",
        "AP",
        "STA",
        "Scan",
        "Channel",
        "Signal",
        "HE20",
        "HE40",
        "HE80",
        "HE160",
        "sae-mixed",
        "sae",
        "psk2",
        "psk-mixed",
        "none",
    }
)

# Translations: key -> {"en": ..., "zh": ...}
_TRANSLATIONS: dict[str, dict[str, str]] = {
    # ConnectionBar
    "bpi_address": {"en": "BPi Address:", "zh": "BPi 地址:"},
    "username": {"en": "Username:", "zh": "用户名:"},
    "password": {"en": "Password:", "zh": "密码:"},
    "connect": {"en": "Connect", "zh": "连接"},
    "disconnect": {"en": "Disconnect", "zh": "断开"},
    "disconnected": {"en": "Disconnected", "zh": "未连接"},
    "connected": {"en": "Connected", "zh": "已连接"},
    "language": {"en": "Language:", "zh": "语言:"},
    # MainWindow log messages
    "app_started": {
        "en": "Application started. Enter BPi address and password to connect.",
        "zh": "应用已启动。请输入 BPi 地址和密码进行连接。",
    },
    "connecting_to": {"en": "Connecting to {host}...", "zh": "正在连接 {host}..."},
    "connected_found_radios": {
        "en": "Connected. Found {count} radio(s).",
        "zh": "已连接。发现 {count} 个 Radio。",
    },
    "auth_failed": {"en": "Authentication failed. Check password.", "zh": "认证失败，请检查密码。"},
    "connection_failed": {"en": "Connection failed: {error}", "zh": "连接失败: {error}"},
    "disconnected_log": {"en": "Disconnected.", "zh": "已断开连接。"},
    "discovered_existing_vifs": {
        "en": "Discovered {count} existing VIF(s) from previous session.",
        "zh": "发现 {count} 个上一次会话残留的 VIF。",
    },
    "scanning_on": {"en": "Scanning on {radio}...", "zh": "正在 {radio} 上扫描..."},
    "scan_complete": {
        "en": "Scan complete. Found {count} AP(s).",
        "zh": "扫描完成。发现 {count} 个 AP。",
    },
    "scan_failed": {"en": "Scan failed: {error}", "zh": "扫描失败: {error}"},
    "vif_op_in_progress": {
        "en": "Another VIF operation is in progress.",
        "zh": "另一个 VIF 操作正在进行中。",
    },
    "creating_vif": {
        "en": "Creating VIF-{index} -> {ssid} ({bssid})...",
        "zh": "正在创建 VIF-{index} -> {ssid} ({bssid})...",
    },
    "vif_created": {"en": "VIF-{index} created successfully.", "zh": "VIF-{index} 创建成功。"},
    "create_vif_failed": {"en": "Create VIF failed: {error}", "zh": "创建 VIF 失败: {error}"},
    "deleting_vif": {"en": "Deleting VIF-{index}...", "zh": "正在删除 VIF-{index}..."},
    "vif_deleted": {"en": "VIF-{index} deleted.", "zh": "VIF-{index} 已删除。"},
    "delete_vif_failed": {"en": "Delete VIF failed: {error}", "zh": "删除 VIF 失败: {error}"},
    # ScanPanel
    "radio": {"en": "Radio:", "zh": "Radio:"},
    "scan": {"en": "Scan", "zh": "扫描"},
    "associate": {"en": "Associate", "zh": "关联"},
    "encryption_label": {"en": "Encryption:", "zh": "加密方式:"},
    "password_label": {"en": "Password:", "zh": "密码:"},
    "create_vif_btn": {"en": "Create Wireless Client", "zh": "创建无线客户端"},
    "count_label": {"en": "Count:", "zh": "数量:"},
    "max_vifs_reached": {
        "en": "Cannot create {requested} VIFs: limit is {max}, already have {existing}.",
        "zh": "无法创建 {requested} 个 VIF：上限 {max}，已有 {existing} 个。",
    },
    "batch_start": {
        "en": "Starting batch: {count} VIF(s) -> {ssid} ({bssid})",
        "zh": "开始批量创建：{count} 个 VIF -> {ssid} ({bssid})",
    },
    "batch_completed": {
        "en": "Batch creation completed.",
        "zh": "批量创建完成。",
    },
    "vif_online": {"en": "VIF-{index} online, IP: {ip}", "zh": "VIF-{index} 在线，IP: {ip}"},
    "vif_offline": {
        "en": "VIF-{index} associated but no IP (DHCP failed)",
        "zh": "VIF-{index} 已关联但未获取 IP（DHCP 失败）",
    },
    "vif_disconnect": {
        "en": "VIF-{index} wireless association failed",
        "zh": "VIF-{index} 无线关联失败",
    },
    "cleanup_vifs": {
        "en": "Cleaning up VIFs on BPi...",
        "zh": "正在清理 BPi 上的 VIF...",
    },
    "deleting_all_vifs": {
        "en": "Deleting all VIFs...",
        "zh": "正在删除所有 VIF...",
    },
    "all_vifs_deleted": {
        "en": "All VIFs deleted.",
        "zh": "所有 VIF 已删除。",
    },
    "cleanup_skipped_lan_change": {
        "en": (
            "Skipping VIF cleanup: a LAN IP change is in progress. "
            "Residual VIFs will be discovered on next connect."
        ),
        "zh": "跳过 VIF 清理：LAN IP 修改进行中。残留 VIF 将在下次连接时自动发现。",
    },
    "scan_unavailable": {"en": "Scan Unavailable", "zh": "扫描不可用"},
    "scan_blocked_max_vifs": {
        "en": "VIF count reached hardware limit ({max}). Scan unavailable. Delete some VIFs first.",
        "zh": "VIF 数量已达硬件上限（{max}），扫描功能不可用。请先删除部分 VIF。",
    },
    "table_header_ssid": {"en": "SSID", "zh": "SSID"},
    "table_header_bssid": {"en": "BSSID", "zh": "BSSID"},
    "table_header_ch": {"en": "Ch", "zh": "信道"},
    "table_header_signal": {"en": "Signal", "zh": "信号"},
    "table_header_encryption": {"en": "Encryption", "zh": "加密"},
    # VifPanel
    "virtual_interfaces": {"en": "Virtual Interfaces", "zh": "虚拟接口"},
    "table_header_index": {"en": "Index", "zh": "序号"},
    "table_header_radio": {"en": "Radio", "zh": "Radio"},
    "table_header_status": {"en": "Status", "zh": "状态"},
    "delete_selected": {"en": "Delete Selected", "zh": "删除选中"},
    "delete_all": {"en": "Delete All", "zh": "全部删除"},
    "creating": {"en": "creating...", "zh": "创建中..."},
    # ClientPanel
    "virtual_clients": {"en": "Virtual Clients", "zh": "虚拟客户端"},
    "client_interface": {"en": "Interface", "zh": "接口名称"},
    "client_radio": {"en": "Radio", "zh": "Radio"},
    "client_band": {"en": "Band", "zh": "频段"},
    "client_mac": {"en": "MAC Address", "zh": "MAC 地址"},
    "client_ip": {"en": "IP Address", "zh": "IP 地址"},
    "client_status": {"en": "Status", "zh": "状态"},
    "status_online": {"en": "online", "zh": "在线"},
    "status_offline": {"en": "offline", "zh": "离线"},
    "status_disconnect": {"en": "disconnect", "zh": "未关联"},
    # WiredPanel
    "tab_wired": {"en": "Virtual Wired Clients", "zh": "虚拟有线客户端"},
    "wired_group": {"en": "Virtual Wired Clients", "zh": "虚拟有线客户端"},
    "wired_count": {"en": "Count:", "zh": "数量:"},
    "wired_vlan": {"en": "VLAN ID (optional):", "zh": "VLAN ID（可选）:"},
    "wired_vlan_col": {"en": "VLAN", "zh": "VLAN"},
    "wired_vlan_placeholder": {"en": "1-4094 or leave empty", "zh": "1-4094 或留空"},
    "wired_create_btn": {"en": "Create Wired Clients", "zh": "创建有线客户端"},
    "wired_vlan_invalid": {
        "en": "VLAN ID must be 1-4094 or empty",
        "zh": "VLAN ID 须为 1–4094 的整数或留空",
    },
    "wired_no_clients": {
        "en": "No wired clients on the device.",
        "zh": "设备上没有虚拟有线客户端。",
    },
    "wired_refreshed": {
        "en": "Wired client list refreshed: {count}.",
        "zh": "有线客户端列表已刷新：共 {count} 个。",
    },
    "wired_created_done": {
        "en": "Created {ok}/{total} wired clients.",
        "zh": "创建完成：成功 {ok}/{total} 个。",
    },
    "wired_probe_failed": {
        "en": "Wired client probe failed (device unreachable); keeping current view.",
        "zh": "有线客户端探测失败（设备不可达），保留当前视图。",
    },
    "cleanup_wired": {"en": "Cleaning up wired clients...", "zh": "正在清理虚拟有线客户端..."},
    # Tabs
    "tab_scan_create": {"en": "Virtual Wireless Clients", "zh": "虚拟无线客户端"},
    "tab_clients": {"en": "Clients", "zh": "客户端"},
    # SystemPanel
    "tab_system": {"en": "System", "zh": "系统信息"},
    "board_info": {"en": "Board Info", "zh": "设备信息"},
    "model": {"en": "Model", "zh": "型号"},
    "os": {"en": "OS", "zh": "系统"},
    "kernel": {"en": "Kernel", "zh": "内核"},
    "system_stats": {"en": "System Stats", "zh": "系统状态"},
    "uptime": {"en": "Uptime", "zh": "运行时间"},
    "cpu_load": {"en": "CPU Load", "zh": "CPU 负载"},
    "memory": {"en": "Memory", "zh": "内存"},
    "storage": {"en": "Storage", "zh": "存储"},
    "temperature": {"en": "Temperature", "zh": "温度"},
    "fan_control": {"en": "Fan Control", "zh": "风扇控制"},
    "fan_auto": {"en": "Auto", "zh": "自动"},
    "fan_on": {"en": "On", "zh": "开启"},
    "fan_off": {"en": "Off", "zh": "关闭"},
    "refresh": {"en": "Refresh", "zh": "刷新"},
    "refresh_interval": {"en": "Refresh interval:", "zh": "刷新间隔:"},
    "lan_network": {"en": "LAN Network", "zh": "LAN 网络"},
    "current_lan_ip": {"en": "Current LAN IP:", "zh": "当前 LAN IP:"},
    "new_lan_ip": {"en": "New LAN IP:", "zh": "新 LAN IP:"},
    "apply": {"en": "Apply", "zh": "应用"},
    "lan_ip_warning": {
        "en": "Applying will drop the connection and auto-reconnect to the new address.",
        "zh": "应用将立即断开连接，并自动重连到新地址。",
    },
    "lan_ip_busy": {
        "en": "Stop capture, simulation, and VIF operations first.",
        "zh": "请先停止抓包、仿真和 VIF 操作。",
    },
    "lan_ip_success": {
        "en": "LAN IP changed to {ip}. Reconnected.",
        "zh": "LAN IP 已改为 {ip}，重连成功。",
    },
    "lan_ip_write_error": {
        "en": "Failed to change LAN IP: {error}",
        "zh": "修改 LAN IP 失败: {error}",
    },
    "lan_ip_reconnect_error": {
        "en": (
            "LAN IP is now {ip}, but reconnect failed: {error}. "
            "Make sure this PC is on the new subnet (Windows: ipconfig /renew, "
            "or replug the cable), then enter {ip} in the connection bar and "
            "connect manually."
        ),
        "zh": (
            "LAN IP 已改为 {ip}，但重连失败: {error}。"
            "请确认 PC 已获取新网段 IP（可执行 ipconfig /renew 或重新插拔网线），"
            "然后在连接栏输入 {ip} 手动连接。"
        ),
    },
    "pkg_install": {"en": "Package Install", "zh": "软件包安装"},
    "pkg_path": {"en": "APK folder:", "zh": "APK 目录:"},
    "pkg_browse": {"en": "Browse...", "zh": "浏览..."},
    "pkg_browse_title": {"en": "Select folder containing .apk files", "zh": "选择包含 .apk 的目录"},
    "pkg_install_btn": {"en": "Install", "zh": "安装"},
    "pkg_no_apks": {"en": "No .apk files found in {path}", "zh": "{path} 下没有 .apk 文件"},
    "pkg_install_ok": {"en": "Packages installed.", "zh": "软件包安装完成。"},
    "pkg_install_failed": {"en": "Package install failed.", "zh": "软件包安装失败。"},
    "lan_change_busy_op": {
        "en": "A LAN IP change is in progress. Try again when it finishes.",
        "zh": "LAN IP 修改进行中，请稍后再试。",
    },
    "clients_refreshed": {
        "en": "Client list refreshed: {count} on device.",
        "zh": "客户端列表已刷新：设备上共有 {count} 个。",
    },
    "fan_mode_set": {"en": "Fan mode: {mode}", "zh": "风扇模式: {mode}"},
    "fan_mode_failed": {"en": "Failed to set fan mode", "zh": "设置风扇模式失败"},
    # SimulationPanel
    "tab_simulation": {"en": "Simulation", "zh": "业务仿真"},
    "sim_config": {"en": "Simulation Config", "zh": "仿真配置"},
    "sim_duration": {"en": "Duration (min)", "zh": "时长 (分钟)"},
    "sim_web": {"en": "Web Browsing", "zh": "Web 浏览"},
    "sim_download": {"en": "File Download", "zh": "文件下载"},
    "sim_dns": {"en": "DNS Query", "zh": "DNS 查询"},
    "sim_ping": {"en": "Ping", "zh": "Ping"},
    "sim_interval": {"en": "Interval", "zh": "间隔"},
    "sim_rate_limit": {"en": "Rate Limit", "zh": "限速"},
    "sim_target": {"en": "Target", "zh": "目标"},
    "sim_dns_server": {"en": "DNS Server", "zh": "DNS 服务器"},
    "sim_start": {"en": "Start Simulation", "zh": "开始仿真"},
    "sim_stop": {"en": "Stop Simulation", "zh": "停止仿真"},
    "sim_status": {"en": "Simulation Status", "zh": "仿真状态"},
    "sim_col_vif": {"en": "VIF", "zh": "VIF"},
    "sim_col_ip": {"en": "IP", "zh": "IP"},
    "sim_col_rx": {"en": "RX Rate", "zh": "接收速率"},
    "sim_col_tx": {"en": "TX Rate", "zh": "发送速率"},
    "sim_col_web": {"en": "Web", "zh": "Web"},
    "sim_col_download": {"en": "Download", "zh": "下载"},
    "sim_col_dns": {"en": "DNS", "zh": "DNS"},
    "sim_col_ping": {"en": "Ping", "zh": "Ping"},
    "sim_no_vifs": {"en": "No VIFs with IP addresses found.", "zh": "未找到有 IP 地址的 VIF。"},
    "sim_starting": {
        "en": "Starting simulation on {count} VIF(s)...",
        "zh": "正在 {count} 个 VIF 上启动仿真...",
    },
    "sim_stopping": {"en": "Stopping simulation...", "zh": "正在停止仿真..."},
    "sim_completed": {"en": "Simulation completed.", "zh": "仿真完成。"},
    "sim_report_saved": {
        "en": "Report saved: {path}",
        "zh": "报告已保存: {path}",
    },
    # CapturePanel
    "tab_capture": {"en": "Capture", "zh": "抓包"},
    "cap_config": {"en": "Capture Config", "zh": "抓包配置"},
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
}


def tr(key: str, **kwargs: str | int) -> str:
    """Translate a key to the current language. Supports {placeholder} formatting."""
    entry = _TRANSLATIONS.get(key)
    if entry is None:
        return key
    text = entry.get(_current_lang, entry.get("en", key))
    if kwargs:
        text = text.format(**kwargs)
    return text


def get_language() -> str:
    """Return current language code ('en' or 'zh')."""
    return _current_lang


def set_language(lang: str) -> None:
    """Set the current language globally and persist it."""
    global _current_lang  # noqa: PLW0603
    _current_lang = lang
    _save_language(lang)


class LanguageSelector(QWidget):
    """Language toggle widget."""

    language_changed = Signal(str)  # emits "en" or "zh"

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(QLabel(tr("language")))
        self._combo = QComboBox()
        self._combo.addItem("English", "en")
        self._combo.addItem("简体中文", "zh")
        # Set initial value from saved language
        saved = get_language()
        for i in range(self._combo.count()):
            if self._combo.itemData(i) == saved:
                self._combo.setCurrentIndex(i)
                break
        self._combo.currentIndexChanged.connect(self._on_changed)
        layout.addWidget(self._combo)

    def _on_changed(self, index: int) -> None:
        lang = self._combo.currentData()
        if lang:
            set_language(lang)
            self.language_changed.emit(lang)
