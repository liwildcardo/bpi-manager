/**
 * Application root: i18n + antd config, shared device-state context,
 * the fixed left rail (connection + navigation), the tabbed workspace
 * and the bottom log console.
 *
 * Tabs are self-managed to keep antd Tabs' original mount semantics:
 * a pane mounts on first activation and stays mounted afterwards, so
 * unvisited pages never fire API calls and visited pages keep their
 * state (scan results, selection) across switches.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntdApp, ConfigProvider } from 'antd';
import enUS from 'antd/locale/en_US';
import zhCN from 'antd/locale/zh_CN';
import { apiGetState, apiGetSystemInfo, type AppState, type LogEntry, type SystemInfoData } from './api';
import { AppContext } from './app-context';
import { I18nProvider, translateLogEvent, useI18n } from './i18n';
import { on, startEvents, stopEvents, type LogEvent } from './events';
import SideRail, { type TabKey } from './components/SideRail';
import SystemTab from './components/SystemTab';
import WirelessTab from './components/WirelessTab';
import WiredTab from './components/WiredTab';
import CaptureTab from './components/CaptureTab';
import LogPanel from './components/LogPanel';
import CloseHintBanner from './components/CloseHintBanner';
import ErrorBoundary from './components/ErrorBoundary';
import { buildTheme, type ThemeMode } from './theme';

export interface LogItem extends LogEntry {
  id: number;
}

const THEME_KEY = 'bpi-vif-manager-theme';

function readStoredTheme(): ThemeMode | null {
  try {
    const t = localStorage.getItem(THEME_KEY);
    return t === 'light' || t === 'dark' ? t : null;
  } catch {
    return null;
  }
}

/**
 * First value: honour the inline script's pre-paint `data-theme` so antd
 * matches the CSS from render one (no light↔dark flash); fall back to the
 * stored choice, then the OS preference, then dark.
 */
function initialTheme(): ThemeMode {
  if (typeof document !== 'undefined') {
    const attr = document.documentElement.dataset.theme;
    if (attr === 'light' || attr === 'dark') return attr;
  }
  const stored = readStoredTheme();
  if (stored) return stored;
  if (typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: light)').matches) {
    return 'light';
  }
  return 'dark';
}

const PANES: { key: TabKey; element: JSX.Element }[] = [
  { key: 'system', element: <SystemTab /> },
  { key: 'wireless', element: <WirelessTab /> },
  { key: 'wired', element: <WiredTab /> },
  { key: 'capture', element: <CaptureTab /> },
];

function LocalizedApp() {
  const { lang, t } = useI18n();
  const [appState, setAppState] = useState<AppState | null>(null);
  const [sys, setSys] = useState<SystemInfoData | null>(null);
  const [logs, setLogs] = useState<LogItem[]>([]);
  const [active, setActive] = useState<TabKey>('system');
  const [visited, setVisited] = useState<TabKey[]>(['system']);
  const [themeMode, setThemeModeState] = useState<ThemeMode>(initialTheme);
  const connected = Boolean(appState?.connected);

  // One mode drives both layers: antd (below) and html[data-theme] (CSS).
  useEffect(() => {
    document.documentElement.dataset.theme = themeMode;
  }, [themeMode]);

  // Follow the OS while — and only while — the user has no explicit choice.
  useEffect(() => {
    if (typeof matchMedia !== 'function') return;
    const mq = matchMedia('(prefers-color-scheme: light)');
    const onChange = () => {
      if (readStoredTheme()) return;
      setThemeModeState(mq.matches ? 'light' : 'dark');
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const setThemeMode = useCallback((mode: ThemeMode) => {
    setThemeModeState(mode);
    try {
      localStorage.setItem(THEME_KEY, mode);
    } catch {
      // storage unavailable: the choice still applies for this session
    }
  }, []);

  // Latest translate function, so the log fallback always uses the
  // current language without re-subscribing the SSE stream.
  const tRef = useRef(t);
  tRef.current = t;

  const refreshState = useCallback(async (): Promise<AppState | null> => {
    try {
      const state = await apiGetState();
      setAppState(state);
      return state;
    } catch {
      return null;
    }
  }, []);

  // The single system-info poll: the rail vitals and the System tab both
  // read it from context (spec §7).
  const refreshSystem = useCallback(async () => {
    try {
      setSys(await apiGetSystemInfo());
    } catch {
      /* device not reachable — keep the last frame */
    }
  }, []);

  useEffect(() => {
    if (!connected) {
      // Readings go — when the device is gone; a stale frame under an
      // unlit LED would read as live data.
      setSys(null);
      return;
    }
    void refreshSystem();
    const timer = setInterval(() => void refreshSystem(), 5000);
    return () => clearInterval(timer);
  }, [connected, refreshSystem]);

  useEffect(() => {
    startEvents();
    void refreshState();

    const offState = on('state', (event) => {
      // StateEvent is AppState fields at the top level (events.ts contract);
      // no cast so a shape drift fails typecheck instead of silently
      // reading connected as false.
      setAppState(event);
    });
    const offLog = on('log', (event: LogEvent) => {
      const text = translateLogEvent(tRef.current, event);
      setLogs((prev) => {
        const next = [...prev, { id: prev.length ? prev[prev.length - 1].id + 1 : 1, ts: event.ts, level: event.level, text }];
        return next.length > 1000 ? next.slice(next.length - 1000) : next;
      });
    });
    return () => {
      offState();
      offLog();
      stopEvents();
    };
  }, [refreshState]);

  const navigate = useCallback((key: TabKey) => {
    setActive(key);
    setVisited((prev) => (prev.includes(key) ? prev : [...prev, key]));
  }, []);

  const contextValue = useMemo(
    () => ({
      appState,
      setAppState,
      refreshState,
      connected,
      sys,
      refreshSystem,
      themeMode,
      setThemeMode,
    }),
    [appState, refreshState, connected, sys, refreshSystem, themeMode, setThemeMode]
  );

  return (
    <ConfigProvider locale={lang === 'zh' ? zhCN : enUS} theme={buildTheme(themeMode)}>
      <AntdApp>
        <AppContext.Provider value={contextValue}>
          <ErrorBoundary>
            <div className="app-shell">
              <SideRail active={active} onNavigate={navigate} />
              <div className="main">
                <CloseHintBanner />
                <div className="main__body">
                  {PANES.map((pane) => (
                    <div
                      key={pane.key}
                      id={`panel-${pane.key}`}
                      role="tabpanel"
                      aria-labelledby={`tab-${pane.key}`}
                      hidden={active !== pane.key}
                    >
                      {visited.includes(pane.key) ? pane.element : null}
                    </div>
                  ))}
                </div>
                <LogPanel logs={logs} />
              </div>
            </div>
          </ErrorBoundary>
        </AppContext.Provider>
      </AntdApp>
    </ConfigProvider>
  );
}

export default function App() {
  return (
    <I18nProvider>
      <LocalizedApp />
    </I18nProvider>
  );
}
