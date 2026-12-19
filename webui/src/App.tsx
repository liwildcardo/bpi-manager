/**
 * Application root — the K1 "channel console" shell (design spec §5.1).
 *
 *   I18nProvider → FleetProvider → ConfigProvider(theme) → AntdApp
 *     → ErrorBoundary → TopBar
 *                       └ NavRail | main: ChannelStrip + page + FleetLogPanel
 *
 * The channel strip is rendered exactly once here (above every function
 * page); the active page is local state mirrored to the URL hash. The
 * overview, devices, wireless, wired, simulation, monitor and capture pages
 * are real components (Tasks 9–12); the remaining `logs` page renders a
 * `data-placeholder="logs"` placeholder until Task 13 replaces it via
 * `renderPage`.
 *
 * The old single-device components (SideRail, SystemTab, …) are intentionally
 * left on disk and still compile, but nothing in this shell renders or imports
 * them. `LogItem` stays exported because the untouched old `LogPanel.tsx`
 * still imports that type from here.
 */

import { useCallback, useEffect, useState } from 'react';
import { App as AntdApp, ConfigProvider } from 'antd';
import enUS from 'antd/locale/en_US';
import zhCN from 'antd/locale/zh_CN';
import { I18nProvider, useI18n } from './i18n';
import { FleetProvider, useFleet } from './fleet-context';
import type { LogEntry } from './fleet-api';
import ErrorBoundary from './components/ErrorBoundary';
import TopBar from './components/TopBar';
import NavRail, { PAGE_KEYS, PAGE_LABELS, type PageKey } from './components/NavRail';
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
import { buildTheme, type ThemeMode } from './theme';

/** Kept for the untouched legacy LogPanel (`import type { LogItem } from '../App'`). */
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

/** Current page from `#overview` / `#devices` / …; unknown hashes fall back to overview. */
function readPageFromHash(): PageKey {
  if (typeof window === 'undefined') return 'overview';
  const raw = window.location.hash.replace(/^#\/?/, '').trim();
  return (PAGE_KEYS as readonly string[]).includes(raw) ? (raw as PageKey) : 'overview';
}

interface PagePlaceholderProps {
  page: PageKey;
  onNavigate: (page: PageKey) => void;
}

/**
 * Task 8 page body: an identifiable placeholder per page. Every page except
 * `devices` shows the spec's empty state when no router is managed yet.
 */
function PagePlaceholder({ page, onNavigate }: PagePlaceholderProps): JSX.Element {
  const { t } = useI18n();
  const { fleet, loading, error, refresh } = useFleet();
  // Overview and Devices are real pages now; every remaining placeholder is a
  // fleet-wide page that shows the "no routers yet" empty state.
  const noDevices = fleet.devices.length === 0;

  let body: JSX.Element;
  if (loading) {
    // Don't claim "no routers yet" while the first fleet-state fetch is still
    // in flight (context exposes `loading` for exactly this).
    body = (
      <div className="page-empty page-empty--loading" role="status" aria-live="polite">
        <p className="page-empty__text">{t('shell_loading')}</p>
      </div>
    );
  } else if (error) {
    // First load failed: surface the error and offer a refresh instead of the
    // misleading "no routers" empty state.
    body = (
      <div className="page-empty page-empty--error" role="alert">
        <p className="page-empty__text">{t('shell_load_failed', { error })}</p>
        <button type="button" className="btn-amber" onClick={() => void refresh()}>
          {t('refresh')}
        </button>
      </div>
    );
  } else if (noDevices) {
    body = (
      <div className="page-empty">
        <p className="page-empty__text">{t('empty_no_devices')}</p>
        <button
          type="button"
          className="btn-amber"
          onClick={() => onNavigate('devices')}
        >
          {t('empty_go_devices')}
        </button>
      </div>
    );
  } else {
    body = <p className="page-placeholder__hint">{t('page_placeholder')}</p>;
  }

  return (
    <div className="page-placeholder" data-placeholder={page}>
      <header className="page-placeholder__head">
        <h1 className="page-placeholder__title">{t(PAGE_LABELS[page])}</h1>
        <span className="page-placeholder__rule" aria-hidden="true" />
      </header>
      {body}
    </div>
  );
}

/** Route the active page to its component (Tasks 9–12; logs is a placeholder). */
function renderPage(page: PageKey, onNavigate: (page: PageKey) => void): JSX.Element {
  if (page === 'overview') return <OverviewTab onNavigate={onNavigate} />;
  if (page === 'devices') return <DevicesTab />;
  if (page === 'wireless') return <WirelessTab onNavigate={onNavigate} />;
  if (page === 'wired') return <WiredTab onNavigate={onNavigate} />;
  if (page === 'simulation') return <SimulationTab onNavigate={onNavigate} />;
  if (page === 'monitor') return <MonitorTab onNavigate={onNavigate} />;
  if (page === 'capture') return <CaptureTab onNavigate={onNavigate} />;
  return <PagePlaceholder page={page} onNavigate={onNavigate} />;
}

function LocalizedApp(): JSX.Element {
  const { lang } = useI18n();
  const [themeMode, setThemeModeState] = useState<ThemeMode>(initialTheme);
  const [page, setPage] = useState<PageKey>(readPageFromHash);

  useEffect(() => {
    document.title = 'BPI · FLEET';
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
                  {renderPage(page, navigate)}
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
