/**
 * Left instrument rail: identity with connection LED, the connection
 * block (form when disconnected, peer status + Disconnect when
 * connected), tab navigation, language switch and Exit.
 *
 * All connection / exit / language logic is migrated unchanged from
 * the former HeaderBar; only the layout and styling are new.
 */

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { App as AntdApp, Button, Input, Select } from 'antd';
import {
  ApiOutlined,
  CameraOutlined,
  DesktopOutlined,
  DisconnectOutlined,
  MoonOutlined,
  PoweroffOutlined,
  SunOutlined,
  WifiOutlined,
} from '@ant-design/icons';
import {
  apiConnect,
  apiDisconnect,
  apiGetState,
  apiSetLanguage,
  apiShutdown,
  ApiError,
  type AppState,
} from '../api';
import { useAppContext } from '../app-context';
import { useI18n, type Lang } from '../i18n';
import { stopEvents } from '../events';

export type TabKey = 'system' | 'wireless' | 'wired' | 'capture';

const TABS: { key: TabKey; labelKey: string; icon: ReactNode }[] = [
  { key: 'system', labelKey: 'tab_system', icon: <DesktopOutlined /> },
  { key: 'wireless', labelKey: 'tab_scan_create', icon: <WifiOutlined /> },
  { key: 'wired', labelKey: 'tab_wired', icon: <ApiOutlined /> },
  { key: 'capture', labelKey: 'tab_capture', icon: <CameraOutlined /> },
];

interface SideRailProps {
  active: TabKey;
  onNavigate: (key: TabKey) => void;
}

/** 10-segment bar meter: label, segments, monospace percentage. */
function SegmentBar({ label, pct }: { label: string; pct: number | null }) {
  const filled = pct === null ? 0 : Math.max(0, Math.min(10, Math.round(pct / 10)));
  return (
    <div className="meter-row">
      <span className="meter-row__label">{label}</span>
      <div
        className="meter"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct === null ? undefined : Math.round(pct)}
      >
        {Array.from({ length: 10 }, (_, i) => (
          <i
            key={i}
            className={i < filled ? 'meter__seg meter__seg--on' : 'meter__seg'}
            style={{ animationDelay: `${i * 30}ms` }}
          />
        ))}
      </div>
      <span className="meter-row__value">{pct === null ? '—' : `${pct.toFixed(0)}%`}</span>
    </div>
  );
}

export default function SideRail({ active, onNavigate }: SideRailProps) {
  const { t, lang, setLang } = useI18n();
  const { setAppState, refreshState, connected, appState, sys, themeMode, setThemeMode } = useAppContext();
  const { message, modal } = AntdApp.useApp();

  const [host, setHost] = useState('192.168.1.1');
  const [hostEdited, setHostEdited] = useState(false);
  const [username, setUsername] = useState('root');
  const [password, setPassword] = useState('');
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [exiting, setExiting] = useState(false);

  // Remember the last-entered BPi address: localStorage first (works even
  // when the server-side config file is not writable), then the server's
  // persisted last_host, then the default.
  useEffect(() => {
    let cancelled = false;
    const saved = localStorage.getItem('bpi-last-host');
    if (saved && !hostEdited) {
      setHost(saved);
      return;
    }
    apiGetState()
      .then((s) => {
        if (!cancelled && !hostEdited && s.last_host) setHost(s.last_host);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [hostEdited]);

  const handleConnect = async () => {
    const target = host.trim();
    if (!target) return;
    try {
      localStorage.setItem('bpi-last-host', target);
    } catch {
      // storage unavailable (private mode): server-side last_host still applies
    }
    setConnecting(true);
    message.info(t('connecting_to', { host: target }), 3);
    try {
      await apiConnect(target, username.trim() || 'root', password);
      const state: AppState | null = await refreshState();
      message.success(t('connected_found_radios', { count: state?.radios.length ?? 0 }), 5);
    } catch (e) {
      const detail = e instanceof ApiError ? e.message : String(e);
      message.error(t('connection_failed', { error: detail }), 8);
    } finally {
      setConnecting(false);
    }
  };

  const handleDisconnect = async () => {
    setDisconnecting(true);
    try {
      await apiDisconnect();
      setAppState(null);
      await refreshState();
      message.info(t('disconnected_log'));
    } catch (e) {
      message.error(t('connection_failed', { error: e instanceof ApiError ? e.message : String(e) }));
    } finally {
      setDisconnecting(false);
    }
  };

  const handleExit = () => {
    modal.confirm({
      title: t('exit_confirm_title'),
      content: t('exit_confirm'),
      okText: t('exit'),
      okButtonProps: { danger: true },
      cancelText: t('cancel'),
      onOk: async () => {
        setExiting(true);
        const hide = message.loading(t('exit_started'), 0);
        try {
          await apiShutdown();
          hide();
          stopEvents();
          message.success(t('exit_done'), 10);
        } catch (e) {
          hide();
          message.error(t('exit_failed', { error: e instanceof ApiError ? e.message : String(e) }), 8);
        } finally {
          setExiting(false);
        }
      },
    });
  };

  const handleLanguage = (value: Lang) => {
    setLang(value);
    apiSetLanguage(value).catch(() => {
      /* language persistence on the server is best-effort */
    });
  };

  // The one orchestrated moment (spec §8): when the connection comes up,
  // the LED lights and the meters sweep once. Reduced motion (global CSS
  // rule) turns both into an instant state change.
  const [lit, setLit] = useState(false);
  const wasConnected = useRef(connected);
  useEffect(() => {
    if (connected && !wasConnected.current) {
      setLit(true);
      const timer = setTimeout(() => setLit(false), 600);
      wasConnected.current = connected;
      return () => clearTimeout(timer);
    }
    wasConnected.current = connected;
    return undefined;
  }, [connected]);

  // Vitals (read-only; fan control stays in the System tab). The backend
  // swallows per-block errors, so every field may be absent (final review #1).
  const mem = sys?.info?.memory;
  const totalMb = (mem?.total ?? 0) / 1024 / 1024;
  const availMb = (mem?.available ?? 0) / 1024 / 1024;
  const memPct = mem && totalMb > 0 ? (1 - availMb / totalMb) * 100 : null;
  // CPU busy% from raw load1 (ubus Q16 is normalized at collection): the
  // MT7986A is quad-core, so load 4.0 ≈ 100%.
  const load0 = sys?.info?.load?.[0];
  const load1 = typeof load0 === 'number' ? load0 : null;
  const cpuPct = load1 === null ? null : Math.min(100, (load1 / 4) * 100);
  const cpuTemp = sys?.temperatures?.cpu ?? null;

  // Roving tabindex: arrow keys move (and activate) between tabs.
  const onNavKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    const idx = TABS.findIndex((tab) => tab.key === active);
    let next = idx;
    if (e.key === 'ArrowDown') next = (idx + 1) % TABS.length;
    else if (e.key === 'ArrowUp') next = (idx - 1 + TABS.length) % TABS.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = TABS.length - 1;
    else return;
    e.preventDefault();
    onNavigate(TABS[next].key);
    const buttons = document.querySelectorAll<HTMLButtonElement>('.nav__item');
    buttons[next]?.focus();
  };

  return (
    <aside className={lit ? 'rail rail--lit' : 'rail'}>
      <div className="rail__head">
        <span className={connected ? 'led led--on' : 'led'} aria-hidden="true" />
        <span className="rail__identity">
          <span className="rail__app-name">{t('app_title')}</span>
          <span className={connected ? 'rail__status rail__status--on' : 'rail__status'}>
            {connected ? t('connected') : t('disconnected')}
          </span>
        </span>
      </div>

      <div className="rail__section rail__conn">
        {connected ? (
          <>
            <div className="rail__peer">
              <span className="rail__peer-label">{t('bpi_address')}</span>
              <span className="rail__peer-host">{appState?.host || host}</span>
            </div>
            <Button icon={<DisconnectOutlined />} loading={disconnecting} block onClick={() => void handleDisconnect()}>
              {t('disconnect')}
            </Button>
          </>
        ) : (
          <div className="rail__form">
            <label className="rail__label" htmlFor="rail-host">
              {t('bpi_address')}
            </label>
            <Input
              id="rail-host"
              value={host}
              onChange={(e) => {
                setHostEdited(true);
                setHost(e.target.value);
              }}
              disabled={connecting}
              onPressEnter={() => void handleConnect()}
            />
            <label className="rail__label" htmlFor="rail-user">
              {t('username')}
            </label>
            <Input
              id="rail-user"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={connecting}
            />
            <label className="rail__label" htmlFor="rail-pass">
              {t('password')}
            </label>
            <Input.Password
              id="rail-pass"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={connecting}
              onPressEnter={() => void handleConnect()}
            />
            <p className="rail__hint">{t('connect_hint')}</p>
            <Button type="primary" block loading={connecting} onClick={() => void handleConnect()}>
              {t('connect')}
            </Button>
          </div>
        )}
      </div>

      <div className="rail__section rail__vitals">
        <SegmentBar label={t('cpu_load')} pct={cpuPct} />
        <SegmentBar label={t('memory')} pct={memPct} />
        <div className="readout">
          <span className="readout__label">{t('temperature')}</span>
          <span className={cpuTemp !== null && cpuTemp > 80 ? 'readout__value readout__value--hot' : 'readout__value'}>
            {cpuTemp === null ? '—' : `${cpuTemp.toFixed(0)}°C`}
            {cpuTemp !== null && cpuTemp > 80 ? <span className="readout__warn"> ⚠</span> : null}
          </span>
        </div>
      </div>

      <div className="rail__section rail__nav-section">
        <nav className="nav" role="tablist" aria-orientation="vertical" onKeyDown={onNavKeyDown}>
          {TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              id={`tab-${tab.key}`}
              aria-selected={active === tab.key}
              aria-controls={`panel-${tab.key}`}
              tabIndex={active === tab.key ? 0 : -1}
              className={active === tab.key ? 'nav__item nav__item--active' : 'nav__item'}
              onClick={() => onNavigate(tab.key)}
            >
              <span className="nav__icon" aria-hidden="true">
                {tab.icon}
              </span>
              <span className="nav__label">{t(tab.labelKey)}</span>
            </button>
          ))}
        </nav>
      </div>

      <div className="rail__section rail__section--foot">
        <Select
          value={lang}
          aria-label={t('language')}
          style={{ flex: 1 }}
          onChange={handleLanguage}
          options={[
            { value: 'en', label: 'English' },
            { value: 'zh', label: '简体中文' },
          ]}
        />
        <Button
          type="text"
          className="theme-toggle"
          aria-label={t(themeMode === 'light' ? 'theme_dark' : 'theme_light')}
          title={t(themeMode === 'light' ? 'theme_dark' : 'theme_light')}
          icon={themeMode === 'light' ? <MoonOutlined /> : <SunOutlined />}
          onClick={() => setThemeMode(themeMode === 'light' ? 'dark' : 'light')}
        />
        <Button danger icon={<PoweroffOutlined />} loading={exiting} onClick={handleExit}>
          {t('exit')}
        </Button>
      </div>
    </aside>
  );
}
