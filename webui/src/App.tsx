/**
 * Application root — the K1 "channel console" shell (design spec §5.1).
 *
 *   I18nProvider → FleetProvider → ConfigProvider(theme) → AntdApp
 *     → ErrorBoundary → TopBar
 *                       └ NavRail | main: ChannelStrip + page + FleetLogPanel
 *
 * The channel strip is rendered exactly once here (above every function
 * page); the active page is local state mirrored to the URL hash. The
 * overview, devices, wireless, wired, simulation, monitor, capture and logs
 * pages are all real components (Tasks 9–13); every page key has a component,
 * so there is no placeholder left.
 */

import { useCallback, useEffect, useState } from 'react';
import { App as AntdApp, ConfigProvider } from 'antd';
import enUS from 'antd/locale/en_US';
import zhCN from 'antd/locale/zh_CN';
import { I18nProvider, useI18n } from './i18n';
import { FleetProvider } from './fleet-context';
import ErrorBoundary from './components/ErrorBoundary';
import TopBar from './components/TopBar';
import NavRail, { PAGE_KEYS, type PageKey } from './components/NavRail';
import ChannelStrip from './components/ChannelStrip';
import FleetLogPanel from './components/FleetLogPanel';
import CloseHintBanner from './components/CloseHintBanner';
import DevicesTab from './components/DevicesTab';
import OverviewTab from './components/OverviewTab';
import WirelessTab from './components/WirelessTab';
import WiredTab from './components/WiredTab';
import SimulationTab from './components/SimulationTab';
import CaptureTab from './components/CaptureTab';
import MonitorTab from './components/MonitorTab';
import LogsTab from './components/LogsTab';
import { buildTheme, type ThemeMode } from './theme';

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

/** Current page from `#overview` / `#devices` / …; unknown hashes fall back to overview. */
function readPageFromHash(): PageKey {
  if (typeof window === 'undefined') return 'overview';
  const raw = window.location.hash.replace(/^#\/?/, '').trim();
  return (PAGE_KEYS as readonly string[]).includes(raw) ? (raw as PageKey) : 'overview';
}

/** Route the active page to its component (Tasks 9–13; every page is real). */
function renderPage(page: Exclude<PageKey, 'logs'>, onNavigate: (page: PageKey) => void): JSX.Element {
  if (page === 'overview') return <OverviewTab onNavigate={onNavigate} />;
  if (page === 'devices') return <DevicesTab />;
  if (page === 'wireless') return <WirelessTab onNavigate={onNavigate} />;
  if (page === 'wired') return <WiredTab onNavigate={onNavigate} />;
  if (page === 'simulation') return <SimulationTab onNavigate={onNavigate} />;
  if (page === 'monitor') return <MonitorTab onNavigate={onNavigate} />;
  return <CaptureTab onNavigate={onNavigate} />;
}

function LocalizedApp(): JSX.Element {
  const { lang } = useI18n();
  const [themeMode, setThemeModeState] = useState<ThemeMode>(initialTheme);
  const [page, setPage] = useState<PageKey>(readPageFromHash);
  const [reportVisited, setReportVisited] = useState(page === 'logs');

  useEffect(() => {
    document.title = 'VIFLEET';
  }, []);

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

  const toggleTheme = useCallback(() => {
    setThemeMode(themeMode === 'light' ? 'dark' : 'light');
  }, [setThemeMode, themeMode]);

  const navigate = useCallback((next: PageKey) => {
    setPage(next);
    try {
      const { pathname, search } = window.location;
      window.history.replaceState(null, '', `${pathname}${search}#${next}`);
    } catch {
      // hash sync is best-effort (e.g. sandboxed frames)
    }
  }, []);

  // Keep the page in sync with manual hash edits / browser navigation.
  useEffect(() => {
    const onHash = () => setPage(readPageFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  // Every page starts at the top of the single shared scroll container. Without
  // this the previous page's offset (e.g. an expanded device detail row) would
  // carry over and open the next page half scrolled.
  useEffect(() => {
    const body = document.querySelector<HTMLElement>('.main__body');
    if (body) body.scrollTop = 0;
    if (page === 'logs') setReportVisited(true);
  }, [page]);

  return (
    <ConfigProvider locale={lang === 'zh' ? zhCN : enUS} theme={buildTheme(themeMode)}>
      <AntdApp>
        <ErrorBoundary>
          <div className="app-shell">
            <TopBar onNavigate={navigate} />
            <div className="app-shell__body">
              <NavRail
                active={page}
                onNavigate={navigate}
                themeMode={themeMode}
                onToggleTheme={toggleTheme}
              />
              <main className="main">
                <ChannelStrip onNavigate={navigate} />
                <div className="main__body">
                  <CloseHintBanner />
                  {page !== 'logs' && renderPage(page, navigate)}
                  {(reportVisited || page === 'logs') && (
                    <div hidden={page !== 'logs'}>
                      <LogsTab onNavigate={navigate} />
                    </div>
                  )}
                </div>
                <FleetLogPanel />
              </main>
            </div>
          </div>
        </ErrorBoundary>
      </AntdApp>
    </ConfigProvider>
  );
}

export default function App(): JSX.Element {
  return (
    <I18nProvider>
      <FleetProvider>
        <LocalizedApp />
      </FleetProvider>
    </I18nProvider>
  );
}
