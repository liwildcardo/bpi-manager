/**
 * Translation table for the web UI.
 *
 * Keys cover the whole UI plus backend log strings surfaced in the log
 * panel; every entry is fully bilingual (en/zh).
 */

export type Lang = 'en' | 'zh';

export interface Translations {
  [key: string]: { en: string; zh: string };
}

export const translations: Translations = {
  // ConnectionBar
  bpi_address: { en: 'BPi Address:', zh: 'BPi 地址:' },
  username: { en: 'Username:', zh: '用户名:' },
  password: { en: 'Password:', zh: '密码:' },
  connect: { en: 'Connect', zh: '连接' },
  connect_hint: { en: 'Enter the device address and connect.', zh: '填写设备地址后点击连接。' },
  disconnect: { en: 'Disconnect', zh: '断开' },
  disconnected: { en: 'Disconnected', zh: '未连接' },
  connected: { en: 'Connected', zh: '已连接' },
  language: { en: 'Language:', zh: '语言:' },
  theme_light: { en: 'Switch to light theme', zh: '切换到白天主题' },
  theme_dark: { en: 'Switch to dark theme', zh: '切换到深色主题' },
  // MainWindow log messages
  app_started: {
    en: 'Application started. Enter BPi address and password to connect.',
    zh: '应用已启动。请输入 BPi 地址和密码进行连接。',
  },
  connecting_to: { en: 'Connecting to {host}...', zh: '正在连接 {host}...' },
  connected_found_radios: {
    en: 'Connected. Found {count} radio(s).',
    zh: '已连接。发现 {count} 个 Radio。',
  },
  auth_failed: { en: 'Authentication failed. Check password.', zh: '认证失败，请检查密码。' },
  connection_failed: { en: 'Connection failed: {error}', zh: '连接失败: {error}' },
  disconnected_log: { en: 'Disconnected.', zh: '已断开连接。' },
  discovered_existing_vifs: {
    en: 'Discovered {count} existing VIF(s) from previous session.',
    zh: '发现 {count} 个上一次会话残留的 VIF。',
  },
  scanning_on: { en: 'Scanning on {radio}...', zh: '正在 {radio} 上扫描...' },
  scan_complete: {
    en: 'Scan complete. Found {count} AP(s).',
    zh: '扫描完成。发现 {count} 个 AP。',
  },
  scan_failed: { en: 'Scan failed: {error}', zh: '扫描失败: {error}' },
  vif_op_in_progress: {
    en: 'Another VIF operation is in progress.',
    zh: '另一个 VIF 操作正在进行中。',
  },
  creating_vif: {
    en: 'Creating VIF-{index} -> {ssid} ({bssid})...',
    zh: '正在创建 VIF-{index} -> {ssid} ({bssid})...',
  },
  vif_created: { en: 'VIF-{index} created successfully.', zh: 'VIF-{index} 创建成功。' },
  create_vif_failed: { en: 'Create VIF failed: {error}', zh: '创建 VIF 失败: {error}' },
  deleting_vif: { en: 'Deleting VIF-{index}...', zh: '正在删除 VIF-{index}...' },
  vif_deleted: { en: 'VIF-{index} deleted.', zh: 'VIF-{index} 已删除。' },
  deleting_vifs: {
    en: 'Deleting VIFs: {indices}...',
    zh: '正在删除 VIF：{indices}...',
  },
  vifs_deleted: { en: 'VIFs deleted: {indices}.', zh: 'VIF 已删除：{indices}。' },
  reconnect: { en: 'Reconnect', zh: '重连' },
  reconnecting_vifs: {
    en: 'Reconnecting VIFs: {indices}...',
    zh: '正在重连 VIF：{indices}...',
  },
  vifs_reconnect_done: { en: 'Reconnect finished.', zh: '重连完成。' },
  delete_vif_failed: { en: 'Delete VIF failed: {error}', zh: '删除 VIF 失败: {error}' },
  // ScanPanel
  radio: { en: 'Radio:', zh: 'Radio:' },
  scan: { en: 'Scan', zh: '扫描' },
  associate: { en: 'Associate', zh: '关联' },
  encryption_label: { en: 'Encryption:', zh: '加密方式:' },
  password_label: { en: 'Password:', zh: '密码:' },
  create_vif_btn: { en: 'Create Wireless Client', zh: '创建无线客户端' },
  count_label: { en: 'Count:', zh: '数量:' },
  empty_scan: {
    en: 'No results yet. Pick a radio and start a scan.',
    zh: '暂无结果，选择 Radio 后开始扫描。',
  },
  empty_clients: {
    en: 'No wireless clients yet. Scan and create one.',
    zh: '还没有无线客户端，扫描后创建一个。',
  },
  max_vifs_reached: {
    en: 'Cannot create {requested} VIFs: limit is {max}, already have {existing}.',
    zh: '无法创建 {requested} 个 VIF：上限 {max}，已有 {existing} 个。',
  },
  batch_start: {
    en: 'Starting batch: {count} VIF(s) -> {ssid} ({bssid})',
    zh: '开始批量创建：{count} 个 VIF -> {ssid} ({bssid})',
  },
  batch_completed: {
    en: 'Batch creation completed.',
    zh: '批量创建完成。',
  },
  vif_online: { en: 'VIF-{index} online, IP: {ip}', zh: 'VIF-{index} 在线，IP: {ip}' },
  vif_offline: {
    en: 'VIF-{index} associated but no IP (DHCP failed)',
    zh: 'VIF-{index} 已关联但未获取 IP（DHCP 失败）',
  },
  vif_disconnect: {
    en: 'VIF-{index} wireless association failed',
    zh: 'VIF-{index} 无线关联失败',
  },
  cleanup_vifs: {
    en: 'Cleaning up VIFs on BPi...',
    zh: '正在清理 BPi 上的 VIF...',
  },
  deleting_all_vifs: {
    en: 'Deleting all VIFs...',
    zh: '正在删除所有 VIF...',
  },
  all_vifs_deleted: {
    en: 'All VIFs deleted.',
    zh: '所有 VIF 已删除。',
  },
  cleanup_skipped_lan_change: {
    en:
      'Skipping VIF cleanup: a LAN IP change is in progress. ' +
      'Residual VIFs will be discovered on next connect.',
    zh: '跳过 VIF 清理：LAN IP 修改进行中。残留 VIF 将在下次连接时自动发现。',
  },
  scan_unavailable: { en: 'Scan Unavailable', zh: '扫描不可用' },
  scan_blocked_max_vifs: {
    en: 'VIF count reached hardware limit ({max}). Scan unavailable. Delete some VIFs first.',
    zh: 'VIF 数量已达硬件上限（{max}），扫描功能不可用。请先删除部分 VIF。',
  },
  table_header_ssid: { en: 'SSID', zh: 'SSID' },
  table_header_bssid: { en: 'BSSID', zh: 'BSSID' },
  table_header_ch: { en: 'Ch', zh: '信道' },
  table_header_signal: { en: 'Signal', zh: '信号' },
  table_header_encryption: { en: 'Encryption', zh: '加密' },
  // VifPanel
  virtual_interfaces: { en: 'Virtual Interfaces', zh: '虚拟接口' },
  table_header_index: { en: 'Index', zh: '序号' },
  table_header_radio: { en: 'Radio', zh: 'Radio' },
  table_header_status: { en: 'Status', zh: '状态' },
  delete_selected: { en: 'Delete Selected', zh: '删除选中' },
  client_export: { en: 'Export', zh: '导出' },
  delete_all: { en: 'Delete All', zh: '全部删除' },
  creating: { en: 'creating...', zh: '创建中...' },
  // ClientPanel
  virtual_clients: { en: 'Virtual Clients', zh: '虚拟客户端' },
  client_interface: { en: 'Interface', zh: '接口名称' },
  client_radio: { en: 'Radio', zh: 'Radio' },
  client_band: { en: 'Band', zh: '频段' },
  client_mac: { en: 'MAC', zh: 'MAC' },
  client_ip: { en: 'IP Address', zh: 'IP 地址' },
  client_status: { en: 'Status', zh: '状态' },
  client_select: { en: 'Select', zh: '选择' },
  status_online: { en: 'online', zh: '在线' },
  status_offline: { en: 'offline', zh: '离线' },
  status_disconnect: { en: 'disconnect', zh: '未关联' },
  // WiredPanel
  tab_wired: { en: 'Virtual Wired Clients', zh: '虚拟有线客户端' },
  wired_group: { en: 'Virtual Wired Clients', zh: '虚拟有线客户端' },
  wired_count: { en: 'Count:', zh: '数量:' },
  wired_vlan: { en: 'VLAN ID (optional):', zh: 'VLAN ID（可选）:' },
  wired_vlan_col: { en: 'VLAN', zh: 'VLAN' },
  wired_vlan_placeholder: { en: '1-4094 or leave empty', zh: '1-4094 或留空' },
  wired_create_btn: { en: 'Create Wired Clients', zh: '创建有线客户端' },
  wired_vlan_invalid: {
    en: 'VLAN ID must be 1-4094 or empty',
    zh: 'VLAN ID 须为 1–4094 的整数或留空',
  },
  wired_no_clients: {
    en: 'No wired clients on the device.',
    zh: '设备上没有虚拟有线客户端。',
  },
  wired_refreshed: {
    en: 'Wired client list refreshed: {count}.',
    zh: '有线客户端列表已刷新：共 {count} 个。',
  },
  wired_created_done: {
    en: 'Created {ok}/{total} wired clients.',
    zh: '创建完成：成功 {ok}/{total} 个。',
  },
  wired_probe_failed: {
    en: 'Wired client probe failed (device unreachable); keeping current view.',
    zh: '有线客户端探测失败（设备不可达），保留当前视图。',
  },
  cleanup_wired: { en: 'Cleaning up wired clients...', zh: '正在清理虚拟有线客户端...' },
  // Tabs
  tab_scan_create: { en: 'Virtual Wireless Clients', zh: '虚拟无线客户端' },
  tab_clients: { en: 'Clients', zh: '客户端' },
  // SystemPanel
  tab_system: { en: 'System', zh: '系统信息' },
  board_info: { en: 'Board Info', zh: '设备信息' },
  model: { en: 'Model', zh: '型号' },
  os: { en: 'OS', zh: '系统' },
  kernel: { en: 'Kernel', zh: '内核' },
  system_stats: { en: 'System Stats', zh: '系统状态' },
  uptime: { en: 'Uptime', zh: '运行时间' },
  cpu_load: { en: 'CPU Load', zh: 'CPU 负载' },
  memory: { en: 'Memory', zh: '内存' },
  storage: { en: 'Storage', zh: '存储' },
  temperature: { en: 'Temperature', zh: '温度' },
  fan_control: { en: 'Fan Control', zh: '风扇控制' },
  fan_auto: { en: 'Auto', zh: '自动' },
  fan_on: { en: 'On', zh: '开启' },
  fan_off: { en: 'Off', zh: '关闭' },
  refresh: { en: 'Refresh', zh: '刷新' },
  refresh_interval: { en: 'Refresh interval:', zh: '刷新间隔:' },
  lan_network: { en: 'LAN Network', zh: 'LAN 网络' },
  current_lan_ip: { en: 'Current LAN IP:', zh: '当前 LAN IP:' },
  new_lan_ip: { en: 'New LAN IP:', zh: '新 LAN IP:' },
  apply: { en: 'Apply', zh: '应用' },
  lan_ip_warning: {
    en: 'Applying will drop the connection and auto-reconnect to the new address.',
    zh: '应用将立即断开连接，并自动重连到新地址。',
  },
  lan_ip_busy: {
    en: 'Stop capture and VIF operations first.',
    zh: '请先停止抓包和 VIF 操作。',
  },
  lan_ip_success: {
    en: 'LAN IP changed to {ip}. Reconnected.',
    zh: 'LAN IP 已改为 {ip}，重连成功。',
  },
  lan_ip_write_error: {
    en: 'Failed to change LAN IP: {error}',
    zh: '修改 LAN IP 失败: {error}',
  },
  lan_ip_reconnect_error: {
    en:
      'LAN IP is now {ip}, but reconnect failed: {error}. ' +
      'Make sure this PC is on the new subnet (Windows: ipconfig /renew, ' +
      'or replug the cable), then enter {ip} in the connection bar and ' +
      'connect manually.',
    zh:
      'LAN IP 已改为 {ip}，但重连失败: {error}。' +
      '请确认 PC 已获取新网段 IP（可执行 ipconfig /renew 或重新插拔网线），' +
      '然后在连接栏输入 {ip} 手动连接。',
  },
  pkg_install: { en: 'Package Install', zh: '软件包安装' },
  pkg_path: { en: 'APK folder:', zh: 'APK 目录:' },
  pkg_browse: { en: 'Browse...', zh: '浏览...' },
  pkg_browse_title: { en: 'Select folder containing .apk files', zh: '选择包含 .apk 的目录' },
  pkg_install_btn: { en: 'Install', zh: '安装' },
  pkg_no_apks: { en: 'No .apk files found in {path}', zh: '{path} 下没有 .apk 文件' },
  pkg_install_ok: { en: 'Packages installed.', zh: '软件包安装完成。' },
  pkg_install_failed: { en: 'Package install failed.', zh: '软件包安装失败。' },
  lan_change_busy_op: {
    en: 'A LAN IP change is in progress. Try again when it finishes.',
    zh: 'LAN IP 修改进行中，请稍后再试。',
  },
  clients_refreshed: {
    en: 'Client list refreshed: {count} on device.',
    zh: '客户端列表已刷新：设备上共有 {count} 个。',
  },
  fan_mode_set: { en: 'Fan mode: {mode}', zh: '风扇模式: {mode}' },
  fan_mode_failed: { en: 'Failed to set fan mode', zh: '设置风扇模式失败' },
  // CapturePanel
  tab_capture: { en: 'Capture', zh: '抓包' },
  cap_config: { en: 'Capture Config', zh: '抓包配置' },
  cap_2g: { en: '2.4G (phy0)', zh: '2.4G (phy0)' },
  cap_5g: { en: '5G (phy1)', zh: '5G (phy1)' },
  cap_channel: { en: 'Channel', zh: '信道' },
  cap_bandwidth: { en: 'Bandwidth', zh: '带宽' },
  cap_save_path: { en: 'Save Path', zh: '保存路径' },
  cap_browse: { en: 'Browse…', zh: '浏览…' },
  cap_start: { en: 'Start Capture', zh: '开始抓包' },
  cap_stop: { en: 'Stop Capture', zh: '停止抓包' },
  cap_status: { en: 'Capture Status', zh: '抓包状态' },
  cap_col_iface: { en: 'Interface', zh: '接口' },
  cap_col_state: { en: 'State', zh: '状态' },
  cap_col_channel: { en: 'Channel', zh: '信道' },
  cap_col_packets: { en: 'Packets', zh: '包数' },
  cap_col_size: { en: 'Size', zh: '大小' },
  cap_capturing: { en: 'Capturing', zh: '抓包中' },
  cap_stopped: { en: 'Stopped', zh: '已停止' },
  cap_idle: { en: 'Idle', zh: '空闲' },

  // ── Web-only keys ──────────────────────────────────────────────
  app_title: { en: 'BPi VIF Manager', zh: 'BPi VIF Manager' },
  exit: { en: 'Exit', zh: '退出' },
  exit_confirm_title: { en: 'Confirm Exit', zh: '退出确认' },
  exit_confirm: {
    en: 'The app will clean up residual virtual interfaces on the device before exiting. Continue?',
    zh: '退出时将清理设备上的残留虚拟接口。确定退出吗？',
  },
  exit_started: { en: 'Cleaning up and shutting down...', zh: '正在清理并退出...' },
  exit_done: {
    en: 'Cleanup finished. You can close this browser tab.',
    zh: '清理完成，可以关闭此浏览器标签页。',
  },
  exit_failed: { en: 'Exit failed: {error}', zh: '退出失败: {error}' },
  close_hint: {
    en: 'Closing this tab exits the tool and restores the BPi. Once you have interacted with the page, the browser asks for confirmation first.',
    zh: '关闭浏览器标签页将退出工具并恢复 BPi。页面有过操作后，浏览器会先弹出确认框。',
  },
  close_hint_ok: { en: 'Got it', zh: '知道了' },
  cancel: { en: 'Cancel', zh: '取消' },
  ok: { en: 'OK', zh: '确定' },
  logs_title: { en: 'Logs', zh: '日志' },
  upload_apks: { en: 'APK files:', zh: 'APK 文件:' },
  select_apk_files: { en: 'Select .apk files', zh: '选择 .apk 文件' },
  pkg_no_files_selected: { en: 'Please select .apk files first.', zh: '请先选择 .apk 文件。' },
  pkg_uploading: { en: 'Uploading and installing packages...', zh: '正在上传并安装软件包...' },
  cap_save_path_placeholder: {
    en: 'Absolute path on this PC, or a path relative to the tool folder; leave empty to use {default_dir}',
    zh: '本机上的绝对路径或相对工具文件夹的路径；留空则使用 {default_dir}',
  },
  cap_stop_iface_hint: {
    en: 'Double-click a row to stop that capture.',
    zh: '双击表格行可停止该接口的抓包。',
  },
  default_save_dir: { en: 'Default: {dir}', zh: '默认：{dir}' },
  resolved_save_dir: { en: 'Saves to: {dir}', zh: '实际保存到：{dir}' },
  cap_browse_title: { en: 'Select Save Folder', zh: '选择保存目录' },
  cap_browse_up: { en: 'Up', zh: '上一级' },
  cap_browse_select: { en: 'Select This Folder', zh: '选择此文件夹' },
  cap_browse_cancel: { en: 'Cancel', zh: '取消' },
  cap_browse_empty: { en: 'No subfolders here', zh: '此目录下没有子目录' },
  cap_browse_loading: { en: 'Loading…', zh: '加载中…' },
  cap_browse_load_failed: { en: 'Failed to list: {error}', zh: '读取目录失败: {error}' },
  cap_browse_roots: { en: 'This PC', zh: '此电脑' },
  busy: { en: 'Busy...', zh: '处理中...' },
  wired_deleted: { en: 'Wired clients deleted.', zh: '有线客户端已删除。' },
  wired_create_failed: {
    en: 'Create wired clients failed: {error}',
    zh: '创建有线客户端失败: {error}',
  },
  wired_delete_failed: {
    en: 'Delete wired clients failed: {error}',
    zh: '删除有线客户端失败: {error}',
  },
  cap_started_ok: { en: 'Capture started.', zh: '抓包已开始。' },
  cap_stopped_ok: { en: 'Capture stopped.', zh: '抓包已停止。' },
  cap_start_failed: { en: 'Start capture failed: {error}', zh: '开始抓包失败: {error}' },
  cap_stop_failed: { en: 'Stop capture failed: {error}', zh: '停止抓包失败: {error}' },
  // Business simulation (download)
  sim_title: { en: 'Business Simulation', zh: '业务仿真' },
  sim_type: { en: 'Type:', zh: '业务类型:' },
  sim_type_download: { en: 'Large File Download', zh: '大文件下载' },
  sim_url: { en: 'Download URL:', zh: '下载链接:' },
  sim_rate_limit: { en: 'Per-client limit (Mbps):', zh: '单客户端限速(Mbps):' },
  sim_start_selected: { en: 'Run Selected', zh: '按选中执行' },
  sim_start_all: { en: 'Run All', zh: '全部执行' },
  sim_stop: { en: 'Stop', zh: '停止' },
  sim_status_queued: { en: 'Queued', zh: '排队中' },
  sim_status_running: { en: 'Downloading', zh: '下载中' },
  sim_status_success: { en: 'Success', zh: '下载成功' },
  sim_status_failed: { en: 'Failed', zh: '失败' },
  sim_status_stopped: { en: 'Stopped', zh: '已停止' },
  sim_col_traffic: { en: 'Downloaded', zh: '已下载流量' },
  sim_col_speed: { en: 'Speed', zh: '瞬时速度' },
  sim_delete_row: { en: 'Delete', zh: '删除' },
  sim_delete_row_failed: {
    en: 'Only finished entries can be deleted.',
    zh: '只能删除已结束的条目。',
  },
  sim_preset: { en: 'Preset link:', zh: '预置链接:' },
  sim_preset_placeholder: {
    en: 'Pick a preset (fills the URL box)',
    zh: '选择预置下载链接（自动填入下方）',
  },

  // ── Fleet refactor: K1 channel-console shell ────────────────────
  nav_label: { en: 'Main navigation', zh: '主导航' },
  nav_caption: { en: 'Pages', zh: '功能页' },
  nav_overview: { en: 'Overview', zh: '集群总览' },
  nav_devices: { en: 'Devices', zh: '设备' },
  nav_wireless: { en: 'Virtual Wireless', zh: '虚拟无线' },
  nav_wired: { en: 'Virtual Wired', zh: '虚拟有线' },
  nav_simulation: { en: 'Simulation', zh: '业务仿真' },
  nav_monitor: { en: 'Monitor', zh: '监控' },
  nav_capture: { en: 'Capture', zh: '抓包' },
  nav_logs: { en: 'Logs & Export', zh: '日志导出' },
  // Top bar
  top_actions_label: { en: 'Fleet actions', zh: '全群动作' },
  top_sim_start: { en: '▶ Fleet Simulation', zh: '▶ 全群仿真' },
  top_sim_stop: { en: '⏹ Stop', zh: '⏹ 停止' },
  top_export: { en: '⬇ Export Logs', zh: '⬇ 导出日志' },
  top_online: { en: '{online}/{total} online', zh: '{online}/{total} 在线' },
  top_go_simulation: { en: 'Open the simulation page', zh: '打开仿真页' },
  top_go_logs: { en: 'Open the log export page', zh: '打开日志导出页' },
  top_stop_hint: {
    en: 'No fleet simulation is running',
    zh: '没有运行中的全群仿真',
  },
  // Channel strip (scope is the one global control surface)
  ch_strip_label: { en: 'Device channels', zh: '设备通道' },
  ch_master_label: { en: 'Scope controls', zh: '作用域主控' },
  scope_all: { en: 'All', zh: '全部' },
  scope_online: { en: 'Online only', zh: '仅在线' },
  scope_all_hint: { en: 'Put every device in scope', zh: '把全部设备纳入作用域' },
  scope_online_hint: {
    en: 'Put only online devices in scope',
    zh: '只把在线设备纳入作用域',
  },
  ch_solo: { en: 'Solo', zh: '独奏' },
  ch_solo_hint: { en: 'Narrow scope to this device', zh: '把作用域收缩为该设备' },
  ch_restore: { en: 'Restore the previous scope', zh: '恢复原作用域' },
  ch_off: { en: 'Close', zh: '关闭' },
  ch_on: { en: 'Enable', zh: '开启' },
  ch_add: { en: '＋ Add', zh: '＋ 添加' },
  ch_add_hint: { en: 'Add this device back to scope', zh: '把该设备加入作用域' },
  ch_add_device_hint: { en: 'Add a router on the Devices page', zh: '去设备页添加路由器' },
  ch_remove_hint: { en: 'Remove this device from scope', zh: '把该设备移出作用域' },
  ch_retry: { en: 'Retry', zh: '重试连接' },
  ch_offline: { en: 'Offline', zh: '离线' },
  ch_connecting: { en: 'Connecting…', zh: '连接中…' },
  ch_disconnected: { en: 'Disconnected', zh: '未连接' },
  ch_connect: { en: 'Connect', zh: '连接' },
  ch_connect_hint: { en: 'Open a session to this device', zh: '连接该设备' },
  ch_clients: { en: '{count} cli', zh: '{count} 客户端' },
  ch_clients_label: { en: 'Clients', zh: '客户端数' },
  ch_sim_running: { en: 'Online · Sim', zh: '在线 · 仿真中' },
  ch_capturing: { en: 'Online · Capture', zh: '在线 · 抓包中' },
  ch_idle: { en: 'Online · Idle', zh: '在线 · 未启动' },
  ch_last_status: { en: 'Last status', zh: '最后状态' },
  ch_empty: {
    en: 'No routers yet — add your first on the Devices page.',
    zh: '还没有路由器——去设备页添加第一台。',
  },
  // Fleet log console
  flog_global: { en: 'System', zh: '系统' },
  flog_filter_label: { en: 'Log filter', zh: '日志过滤' },
  flog_filter_scope: { en: 'Follow scope', zh: '跟随作用域' },
  flog_filter_all: { en: 'All devices', zh: '全部设备' },
  flog_filter_device: { en: 'Filter logs by device', zh: '按设备过滤日志' },
  flog_clear: { en: 'Clear', zh: '清空' },
  flog_empty: {
    en: 'No log entries for this filter yet.',
    zh: '当前过滤条件下暂无日志。',
  },
  // Page placeholders & empty state
  shell_loading: { en: 'Loading fleet state…', zh: '正在加载设备状态…' },
  shell_load_failed: {
    en: 'Could not load fleet state: {error}',
    zh: '加载设备状态失败：{error}',
  },
  shell_load_failed_short: { en: 'Fleet state unavailable', zh: '设备状态加载失败' },
  page_placeholder: {
    en: 'This page will be implemented in a later step.',
    zh: '该页面将在后续任务中实现。',
  },
  empty_no_devices: {
    en: 'No routers yet — add your first one on the Devices page.',
    zh: '还没有路由器——去设备页添加第一台。',
  },
  empty_go_devices: { en: 'Go to Devices', zh: '去设备页' },
};
