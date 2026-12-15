/**
 * API fixtures for screenshot capture: the page under test must show
 * connected / populated / capturing states without touching a real
 * device. Routes are matched by method + URL substring; anything not
 * matched is passed through to the live server (which the UI does not
 * call in these states).
 *
 * Run: imported by scripts/screenshot.mjs
 */

const ok = (data) => JSON.stringify({ ok: true, data });

const radios = [
  {
    name: 'radio0',
    band: '2g',
    channel: 6,
    htmode: 'HE20',
    device_path: 'platform/18000000.wifi',
    display_name: 'radio0 (2.4G ch6)',
  },
  {
    name: 'radio1',
    band: '5g',
    channel: 36,
    htmode: 'HE80',
    device_path: 'platform/18040000.wifi',
    display_name: 'radio1 (5G ch36)',
  },
];

const systemInfo = {
  board: {
    model: 'BPI-R3 Mini',
    kernel: '6.6.30',
    release: { distribution: 'OpenWrt', version: '24.10' },
  },
  info: {
    uptime: 273600,
    load: [0.34, 0.29, 0.21],
    memory: { total: 512 * 1024 * 1024, available: 302 * 1024 * 1024 },
    root: { total: 1024000, free: 612000 },
  },
  temperatures: { cpu: 47, wifi_2g: 44, wifi_5g: 45 },
  fan: { visible: true, mode: 'auto', enable: 1, pwm: 128 },
  lan_ip: '192.168.1.1',
};

const vifs = [
  { index: 1, radio_name: 'radio0', ssid: 'Lab-AP-2G', bssid: 'A4:2B:8C:11:22:31', ip_address: '192.168.1.101', state: 'online', macaddr: '02:41:2A:11:22:31', band: '2g' },
  { index: 2, radio_name: 'radio0', ssid: 'Lab-AP-2G', bssid: 'A4:2B:8C:11:22:31', ip_address: '192.168.1.102', state: 'online', macaddr: '02:41:2A:11:22:32', band: '2g' },
  { index: 3, radio_name: 'radio0', ssid: 'Cafe-Guest', bssid: 'A4:2B:8C:11:22:77', ip_address: '192.168.1.103', state: 'offline', macaddr: '02:41:2A:11:22:33', band: '2g' },
  { index: 4, radio_name: 'radio1', ssid: 'Lab-AP-5G', bssid: 'A4:2B:8C:55:66:01', ip_address: '192.168.1.104', state: 'online', macaddr: '02:41:2A:55:66:01', band: '5g' },
  { index: 5, radio_name: 'radio1', ssid: 'Lab-AP-5G', bssid: 'A4:2B:8C:55:66:01', ip_address: '', state: 'offline', macaddr: '02:41:2A:55:66:02', band: '5g' },
  { index: 6, radio_name: 'radio1', ssid: 'Lab-AP-5G', bssid: 'A4:2B:8C:55:66:01', ip_address: '', state: 'disconnect', macaddr: '02:41:2A:55:66:03', band: '5g' },
];

const wired = [
  { index: 1, macaddr: '02:77:00:AA:00:01', vlan_id: 10, ip_address: '192.168.1.201', state: 'online' },
  { index: 2, macaddr: '02:77:00:AA:00:02', vlan_id: 20, ip_address: '192.168.1.202', state: 'online' },
  { index: 3, macaddr: '02:77:00:AA:00:03', vlan_id: null, ip_address: '192.168.1.203', state: 'offline' },
  { index: 4, macaddr: '02:77:00:AA:00:04', vlan_id: null, ip_address: '', state: 'disconnect' },
];

const captures = [
  { iface: 'mon0', state: 'capturing', channel: 26, bandwidth: 'HT40+', packets: 18432, size_bytes: 14680064 },
  { iface: 'mon1', state: 'capturing', channel: 149, bandwidth: '80MHz', packets: 9211, size_bytes: 7130317 },
];

const simRows = [
  { index: 1, iface: 'wcl0', mac: '02:77:00:AA:00:01', ip: '192.168.1.201', state: 'running', bytes: 5242880, speed_bps: 131072 },
  { index: 2, iface: 'wcl1', mac: '02:77:00:AA:00:02', ip: '192.168.1.202', state: 'success', bytes: 24800000, speed_bps: 0 },
  { index: 3, iface: 'wcl2', mac: '02:77:00:AA:00:03', ip: '192.168.1.203', state: 'failed', bytes: 1048576, speed_bps: 0 },
  { index: 4, iface: 'wcl3', mac: '02:77:00:AA:00:04', ip: '', state: 'queued', bytes: 0, speed_bps: 0 },
];

const aps = [
  { ssid: 'Lab-AP-2G', bssid: 'A4:2B:8C:11:22:31', channel: 6, signal: -41, encryption: 'WPA2', frequency: 2437, uci_encryption: 'psk2' },
  { ssid: 'Cafe-Guest', bssid: 'A4:2B:8C:11:22:77', channel: 1, signal: -58, encryption: 'WPA2', frequency: 2412, uci_encryption: 'psk2' },
  { ssid: 'TP-Link_4F2', bssid: '50:C7:BF:4F:22:01', channel: 11, signal: -67, encryption: 'WPA3', frequency: 2462, uci_encryption: 'sae' },
  { ssid: 'ChinaNet-abc', bssid: 'AC:84:C6:9E:10:02', channel: 13, signal: -79, encryption: 'WPA/WPA2', frequency: 2472, uci_encryption: 'psk-mixed' },
  { ssid: 'Lab-AP-5G', bssid: 'A4:2B:8C:55:66:01', channel: 36, signal: -38, encryption: 'WPA2', frequency: 5180, uci_encryption: 'psk2' },
  { ssid: 'Office-5G', bssid: '24:6F:28:77:55:10', channel: 44, signal: -62, encryption: 'WPA3', frequency: 5220, uci_encryption: 'sae' },
  { ssid: 'OpenLab', bssid: '18:65:90:AA:BB:01', channel: 48, signal: -71, encryption: 'Open', frequency: 5240, uci_encryption: 'none' },
  { ssid: 'Neighbor-5G', bssid: 'E8:48:B8:21:33:04', channel: 149, signal: -83, encryption: 'WPA2', frequency: 5745, uci_encryption: 'psk2' },
];

function stateFor(variant) {
  const connected = variant !== 'disconnected';
  const rich = variant === 'data' || variant === 'capturing';
  return {
    connected,
    host: '192.168.1.1',
    last_host: '',
    username: 'root',
    radios,
    max_stas: 19,
    vif_indices: rich ? { radio0: [1, 2, 3], radio1: [4, 5, 6] } : {},
    locks: { vif: false, wired: false, lan_ip: false },
    poll: { vif_interval: 10, wired_interval: 10 },
    captures: variant === 'capturing' ? captures : [],
    language: 'en',
    default_save_dir: 'captures',
    default_save_dir_resolved: 'C:\\Tool\\bpi-vif-manager\\captures',
  };
}

function rowsFor(variant, rows) {
  return variant === 'data' || variant === 'capturing' ? rows : [];
}

function logsFor(variant) {
  if (variant === 'disconnected') {
    return [
      { type: 'log', ts: '2026-12-07T10:40:00', level: 'INFO', text: 'Application started. Enter BPi address and password to connect.' },
      { type: 'log', ts: '2026-12-07T10:40:03', level: 'INFO', text: 'Disconnected.' },
    ];
  }
  return [
    { type: 'log', ts: '2026-12-07T10:41:02', level: 'INFO', text: 'Connected. Found 2 radio(s).' },
    { type: 'log', ts: '2026-12-07T10:41:05', level: 'INFO', text: 'Discovered 6 existing VIF(s) from previous session.' },
    { type: 'log', ts: '2026-12-07T10:41:12', level: 'INFO', text: 'Scanning on radio0...' },
    { type: 'log', ts: '2026-12-07T10:41:15', level: 'INFO', text: 'Scan complete. Found 8 AP(s).' },
    { type: 'log', ts: '2026-12-07T10:41:31', level: 'WARN', text: 'VIF-3 associated but no IP (DHCP failed)' },
    { type: 'log', ts: '2026-12-07T10:41:44', level: 'ERROR', text: 'Create VIF failed: ubus call wireless failed' },
  ];
}

function sseBody(variant) {
  const events = [{ type: 'state', ...stateFor(variant) }];
  events.push({ type: 'vifs', items: rowsFor(variant, vifs) });
  events.push({ type: 'wired', items: rowsFor(variant, wired) });
  if (variant === 'capturing') {
    for (const c of captures) {
      events.push({ type: 'capture-stats', iface: c.iface, state: c.state, channel: c.channel, packets: c.packets, size_bytes: c.size_bytes });
    }
  }
  events.push({ type: 'sim-progress', running: variant === 'data' || variant === 'capturing', rows: rowsFor(variant, simRows) });
  events.push(...logsFor(variant));
  return events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join('');
}

/** Enveloped GET /api/state payload for a variant (used by dynamic routes). */
export function statePayload(variant) {
  return JSON.stringify({ ok: true, data: stateFor(variant) });
}

/**
 * @param {'disconnected'|'empty'|'data'|'capturing'|'live'} variant
 * @returns {{ routes: Array<{method: string, match: string, body: string|Function, contentType?: string}> }}
 */
export function fixtures(variant) {
  // 'live' = no interception at all: every request (including the SSE
  // stream) reaches the real backend — used to prove the shell renders
  // against the server's genuinely partial /api/system/info payload.
  if (variant === 'live') return { routes: [] };
  const rich = variant === 'data' || variant === 'capturing';
  const routes = [
    { method: 'GET', match: '/api/state', body: ok(stateFor(variant)) },
    { method: 'GET', match: '/api/fs/dirs', body: ok({ roots: ['C:\\', 'D:\\'] }) },
    { method: 'GET', match: '/api/system/info', body: ok(systemInfo) },
    { method: 'GET', match: '/api/vifs/status', body: ok(rowsFor(variant, vifs)) },
    { method: 'GET', match: '/api/wired/status', body: ok(rowsFor(variant, wired)) },
    { method: 'GET', match: '/api/capture/status', body: ok(variant === 'capturing' ? captures : []) },
    { method: 'GET', match: '/api/simulation/status', body: ok({ running: rich, rows: rowsFor(variant, simRows) }) },
    { method: 'GET', match: '/api/scan', body: ok({ job_id: 'scan-1' }) },
    { method: 'GET', match: '/api/jobs/scan-1', body: ok({ id: 'scan-1', kind: 'scan', state: 'done', result: aps }) },
    { method: 'GET', match: '/api/events', contentType: 'text/event-stream', body: sseBody(variant) },
  ];
  return { routes };
}
