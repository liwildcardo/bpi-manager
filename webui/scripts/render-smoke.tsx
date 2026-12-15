/**
 * Render smoke test: server-renders every screen to catch runtime errors
 * (bad imports, hook misuse, undefined components) without a browser.
 *
 * Run: node scripts/render-smoke.cjs  (after esbuild bundling)
 */

import { renderToString } from 'react-dom/server';
import { App as AntdApp, ConfigProvider } from 'antd';
import enUS from 'antd/locale/en_US';
import React from 'react';
import App from '../src/App';
import { I18nProvider } from '../src/i18n';
import { AppContext } from '../src/app-context';
import SideRail from '../src/components/SideRail';
import Panel from '../src/components/Panel';
import StatusChip from '../src/components/StatusChip';
import SystemTab from '../src/components/SystemTab';
import WirelessTab from '../src/components/WirelessTab';
import WiredTab from '../src/components/WiredTab';
import CaptureTab from '../src/components/CaptureTab';
import { DirPickerBody } from '../src/components/DirPickerModal';
import LogPanel from '../src/components/LogPanel';

/** Shared device-session context values; sys mirrors the /api/system/info fixture. */
const sysFixture = {
  board: { model: 'BPI-R3 Mini', kernel: '6.6.30', release: { distribution: 'OpenWrt', version: '24.10' } },
  info: {
    uptime: 273600,
    load: [0.8, 0.7, 0.6],
    memory: { total: 512 * 1024 * 1024, available: 302 * 1024 * 1024 },
    root: { total: 1024000, free: 612000 },
  },
  temperatures: { cpu: 47, wifi_2g: 44, wifi_5g: 45 },
  fan: { visible: true, mode: 'auto', enable: 1, pwm: 128 },
  lan_ip: '192.168.1.1',
};

const baseContext = {
  setAppState: () => undefined,
  refreshState: async () => null,
  sys: sysFixture,
  refreshSystem: async () => undefined,
  themeMode: 'dark' as const,
  setThemeMode: () => undefined,
};

function wrap(node: React.ReactNode): React.ReactElement {
  return (
    <I18nProvider>
      <ConfigProvider locale={enUS}>
        <AntdApp>
          <AppContext.Provider value={{ ...baseContext, appState: null, connected: false }}>{node}</AppContext.Provider>
        </AntdApp>
      </ConfigProvider>
    </I18nProvider>
  );
}

/**
 * Degraded device payload: GET /api/system/info swallows per-block errors
 * server-side and can legitimately return an empty `info` — the rail must
 * still render (final review, Critical #1).
 */
function wrapDegraded(node: React.ReactNode): React.ReactElement {
  const degradedSys = {
    board: {},
    info: {},
    temperatures: {},
    fan: { visible: false, mode: 'auto', enable: 0, pwm: 0 },
    lan_ip: '',
  };
  return (
    <I18nProvider>
      <ConfigProvider locale={enUS}>
        <AntdApp>
          <AppContext.Provider value={{ ...baseContext, sys: degradedSys, appState: null, connected: false }}>
            {node}
          </AppContext.Provider>
        </AntdApp>
      </ConfigProvider>
    </I18nProvider>
  );
}

/** Wrap with an over-temperature payload: the rail must show the ⚠ mark. */
function wrapHot(node: React.ReactNode): React.ReactElement {
  const hotSys = { ...sysFixture, temperatures: { cpu: 87, wifi_2g: 60, wifi_5g: 62 } };
  return (
    <I18nProvider>
      <ConfigProvider locale={enUS}>
        <AntdApp>
          <AppContext.Provider value={{ ...baseContext, sys: hotSys, appState: null, connected: false }}>
            {node}
          </AppContext.Provider>
        </AntdApp>
      </ConfigProvider>
    </I18nProvider>
  );
}

/** Same as wrap, but with a connected device session. */
function wrapConn(node: React.ReactNode): React.ReactElement {  const appState = {
    connected: true,
    host: '192.168.1.1',
    last_host: '',
    username: 'root',
    radios: [],
    max_stas: 19,
    vif_indices: {},
    locks: { vif: false, wired: false, lan_ip: false },
    poll: { vif_interval: 10, wired_interval: 10 },
    captures: [],
    language: 'en' as const,
  };
  return (
    <I18nProvider>
      <ConfigProvider locale={enUS}>
        <AntdApp>
          <AppContext.Provider value={{ ...baseContext, appState, connected: true }}>{node}</AppContext.Provider>
        </AntdApp>
      </ConfigProvider>
    </I18nProvider>
  );
}

const cases: Record<string, React.ReactElement> = {
  App: <App />,
  SideRailDisconnected: wrap(<SideRail active="system" onNavigate={() => undefined} />),
  SideRailConnected: wrapConn(<SideRail active="wired" onNavigate={() => undefined} />),
  SideRailDegraded: wrapDegraded(<SideRail active="system" onNavigate={() => undefined} />),
  SideRailHot: wrapHot(<SideRail active="system" onNavigate={() => undefined} />),
  SystemTabDegraded: wrapDegraded(<SystemTab />),
  Panel: wrap(<Panel title="Panel Title" meta="meta-right">body-text</Panel>),
  StatusChip: wrap(
    <>
      <StatusChip tone="ok">online</StatusChip>
      <StatusChip tone="warn">offline</StatusChip>
      <StatusChip tone="bad">disconnect</StatusChip>
      <StatusChip tone="live" pulse>capturing</StatusChip>
      <StatusChip tone="neutral">idle</StatusChip>
    </>
  ),
  SystemTab: wrap(<SystemTab />),
  WirelessTab: wrap(<WirelessTab />),
  WiredTab: wrap(<WiredTab />),
  CaptureTab: wrap(<CaptureTab />),
  DirPickerRoots: wrap(
    <DirPickerBody path={null} roots={['C:\\', 'D:\\']} dirs={[]}
      loading={false} error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
  ),
  DirPickerDir: wrap(
    <DirPickerBody path={'C:\\Tool'} roots={[]} dirs={['captures', 'firmware']}
      loading={false} error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
  ),
  DirPickerStates: wrap(
    <>
      <DirPickerBody path={'C:\\a'} roots={[]} dirs={[]}
        loading={false} error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
      <DirPickerBody path={'C:\\b'} roots={[]} dirs={[]}
        loading error={null} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
      <DirPickerBody path={'C:\\c'} roots={[]} dirs={[]}
        loading={false} error={'boom'} onEnter={() => undefined} onUp={() => undefined} onSelect={() => undefined} onCancel={() => undefined} />
    </>
  ),
  LogPanel: wrap(<LogPanel logs={[{ id: 1, ts: Date.now(), level: 'INFO', text: 'hello' }]} />),
};

let failed = 0;
for (const [name, element] of Object.entries(cases)) {
  try {
    const html = renderToString(element);
    if (!html || html.length < 20) throw new Error(`suspiciously empty output (${html.length} chars)`);
    // Layout contract: scan → associate → virtual clients, top to bottom.
    if (name === 'WirelessTab') {
      const scan = html.indexOf('Scan');
      const associate = html.indexOf('Associate');
      const clients = html.indexOf('Virtual Clients');
      if (scan === -1 || associate === -1 || clients === -1 || scan > associate || associate > clients) {
        throw new Error(`card order wrong: Scan@${scan} Associate@${associate} VirtualClients@${clients}`);
      }
      if (html.includes('ant-card')) throw new Error('wireless tab must use Panel, not antd Card');
      if (html.includes('ant-tag')) throw new Error('client status must use StatusChip, not antd Tag');
      if (!html.includes('No results yet')) throw new Error('AP table must show the empty_scan hint');
      if (!html.includes('No wireless clients yet')) throw new Error('client table must show the empty_clients hint');
    }
    if (name === 'Panel') {
      if (!html.includes('panel__title') || !html.includes('Panel Title')) {
        throw new Error('Panel must render its title with the panel__title class');
      }
    }
    if (name === 'StatusChip') {
      for (const cls of ['chip--ok', 'chip--warn', 'chip--bad', 'chip--live', 'chip--neutral', 'chip__dot--pulse']) {
        if (!html.includes(cls)) throw new Error(`missing status chip class: ${cls}`);
      }
    }
    if (name === 'SideRailDisconnected') {
      if (!html.includes('id="rail-host"')) throw new Error('disconnected rail must show the address field');
      if (html.includes('anticon-disconnect')) throw new Error('disconnected rail must not offer Disconnect');
      if (html.includes('anticon-dashboard')) throw new Error('system tab icon must be DesktopOutlined (plan Task 3)');
      if (!html.includes('anticon-desktop')) throw new Error('system tab icon must be DesktopOutlined (plan Task 3)');
      for (const label of ['System', 'Virtual Wireless Clients', 'Virtual Wired Clients', 'Capture']) {
        if (!html.includes(label)) throw new Error(`nav label missing: ${label}`);
      }
      for (const needle of ['47°C', 'CPU Load', '41%', '20%']) {
        if (!html.includes(needle)) throw new Error(`missing vitals readout: ${needle}`);
      }
      if (!html.includes('Switch to light theme')) {
        throw new Error('rail must offer the theme toggle (SSR default dark -> action is light)');
      }
    }
    if (name === 'SideRailHot') {
      if (!html.includes('⚠')) throw new Error('over-temperature readout must show the ⚠ mark (plan Task 5)');
      if (!html.includes('87°C')) throw new Error('hot readout must show the actual temperature');
    }
    if (name === 'SystemTabDegraded') {
      if (html.includes('NaN')) throw new Error('degraded system tab must not render NaN');
      if (html.includes('°C')) throw new Error('degraded system tab must show — instead of 0°C');
      if (html.includes('0.00 / 0.00')) throw new Error('degraded system tab must show — instead of zeroed load');
    }
    if (name === 'SideRailConnected') {
      if (!html.includes('anticon-disconnect')) throw new Error('connected rail must offer Disconnect');
      if (html.includes('id="rail-host"')) throw new Error('connected rail must hide the form');
      if (!html.includes('192.168.1.1')) throw new Error('connected rail must show the host');
    }
    if (name === 'SideRailDegraded') {
      if (!html.includes('rail__vitals')) throw new Error('degraded sys must still render the vitals section');
      if (!html.includes('id="rail-host"')) throw new Error('degraded sys must keep the connection form');
    }
    if (name === 'App') {
      if (html.indexOf('Virtual Clients') !== -1) {
        throw new Error('first render must not mount the wireless pane');
      }
    }
    if (name === 'LogPanel') {
      if (!html.includes('aria-expanded')) throw new Error('log toggle must be a button with aria-expanded');
      if (!html.includes('console__body')) throw new Error('log body must use the console__body class');
      if (!html.includes('log-line--info')) throw new Error('log line must carry its level class');
    }
    if (name === 'SystemTab') {
      if (!html.includes('panel__title')) throw new Error('SystemTab must render Panels');
      if (html.includes('ant-card')) throw new Error('SystemTab must not render antd Cards');
      if (!html.includes('0.80 / 0.70')) {
        throw new Error('SystemTab must show raw load averages (no /100 convention)');
      }
    }
    if (name === 'WiredTab') {
      if (!html.includes('panel__title')) throw new Error('wired tab must render Panels');
      if (html.includes('ant-card')) throw new Error('wired tab must use Panel, not antd Card');
      if (html.includes('ant-tag')) throw new Error('wired/sim status must use StatusChip, not antd Tag');
    }
    if (name === 'CaptureTab') {
      if (!html.includes('panel__title')) throw new Error('capture tab must render Panels');
      if (html.includes('ant-card')) throw new Error('capture tab must use Panel, not antd Card');
      if (html.includes('ant-tag')) throw new Error('capture state must use StatusChip, not antd Tag');
      if (!html.includes('Browse')) throw new Error('capture tab must offer the browse button');
      if (!html.includes('relative to the tool folder')) throw new Error('placeholder copy must explain relative paths');
    }
    if (name === 'DirPickerRoots') {
      for (const needle of ['This PC', 'C:\\', 'D:\\', 'Select This Folder', 'Cancel', 'Up']) {
        if (!html.includes(needle)) throw new Error(`dir picker roots missing: ${needle}`);
      }
      if (!html.includes('disabled=""')) throw new Error('select must be disabled at roots view');
    }
    if (name === 'DirPickerDir') {
      for (const needle of ['C:\\Tool', 'captures', 'firmware', 'Select This Folder']) {
        if (!html.includes(needle)) throw new Error(`dir picker dir view missing: ${needle}`);
      }
      if (html.includes('disabled=""')) throw new Error('nothing should be disabled in dir view');
    }
    if (name === 'DirPickerStates') {
      for (const needle of ['No subfolders here', 'Loading…', 'Failed to list: boom']) {
        if (!html.includes(needle)) throw new Error(`dir picker state missing: ${needle}`);
      }
    }
    console.log(`OK ${name} (${html.length} chars)`);
  } catch (e) {
    failed += 1;
    console.error(`FAIL ${name}:`, e);
  }
}
if (failed > 0) {
  process.exit(1);
}
console.log('All render smoke tests passed.');
