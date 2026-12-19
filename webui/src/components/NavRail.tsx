/**
 * Left navigation rail: the eight function pages (overview, devices, wireless,
 * wired, simulation, monitor, capture, logs) plus the footer utilities
 * (language / theme / graceful exit) carried over from the old side rail.
 *
 * Navigation is plain local state in `App.tsx` (hash-synced); the rail emits
 * the target page key. Roving tabindex + arrow keys move between pages.
 */

import { useState, type KeyboardEvent, type ReactNode } from 'react';
import { App as AntdApp, Button, Select } from 'antd';
import {
  ApiOutlined,
  CameraOutlined,
  DashboardOutlined,
  ExportOutlined,
  HddOutlined,
  LineChartOutlined,
  MoonOutlined,
  PoweroffOutlined,
  SunOutlined,
  ThunderboltOutlined,
  WifiOutlined,
} from '@ant-design/icons';
import { ApiError, apiSetLanguage, apiShutdown } from '../fleet-api';
import { stopEvents } from '../events';
import { useI18n, type Lang } from '../i18n';
import type { ThemeMode } from '../theme';

export type PageKey =
  | 'overview'
  | 'devices'
  | 'wireless'
  | 'wired'
  | 'simulation'
  | 'monitor'
  | 'capture'
  | 'logs';

export const PAGE_KEYS: readonly PageKey[] = [
  'overview',
  'devices',
  'wireless',
  'wired',
  'simulation',
  'monitor',
  'capture',
  'logs',
];

/** i18n key for each page's display label (shared with the App placeholder). */
export const PAGE_LABELS: Record<PageKey, string> = {
  overview: 'nav_overview',
  devices: 'nav_devices',
  wireless: 'nav_wireless',
  wired: 'nav_wired',
  simulation: 'nav_simulation',
  monitor: 'nav_monitor',
  capture: 'nav_capture',
  logs: 'nav_logs',
};

interface NavItem {
  key: PageKey;
  labelKey: string;
  icon: ReactNode;
}

const NAV_ITEMS: NavItem[] = [
  { key: 'overview', labelKey: 'nav_overview', icon: <DashboardOutlined /> },
  { key: 'devices', labelKey: 'nav_devices', icon: <HddOutlined /> },
  { key: 'wireless', labelKey: 'nav_wireless', icon: <WifiOutlined /> },
  { key: 'wired', labelKey: 'nav_wired', icon: <ApiOutlined /> },
  { key: 'simulation', labelKey: 'nav_simulation', icon: <ThunderboltOutlined /> },
  { key: 'monitor', labelKey: 'nav_monitor', icon: <LineChartOutlined /> },
  { key: 'capture', labelKey: 'nav_capture', icon: <CameraOutlined /> },
  { key: 'logs', labelKey: 'nav_logs', icon: <ExportOutlined /> },
];

interface NavRailProps {
  active: PageKey;
  onNavigate: (page: PageKey) => void;
  themeMode: ThemeMode;
  onToggleTheme: () => void;
}

export default function NavRail({
  active,
  onNavigate,
  themeMode,
  onToggleTheme,
}: NavRailProps): JSX.Element {
  const { t, lang, setLang } = useI18n();
  const { message, modal } = AntdApp.useApp();
  const [exiting, setExiting] = useState(false);

  const handleLanguage = (value: Lang) => {
    setLang(value);
    apiSetLanguage(value).catch(() => {
      /* language persistence on the server is best-effort */
    });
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

  // Roving tabindex: arrow keys move (and activate) between pages.
  const onNavKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    const idx = PAGE_KEYS.indexOf(active);
    let next = idx;
    if (e.key === 'ArrowDown') next = (idx + 1) % PAGE_KEYS.length;
    else if (e.key === 'ArrowUp') next = (idx - 1 + PAGE_KEYS.length) % PAGE_KEYS.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = PAGE_KEYS.length - 1;
    else return;
    e.preventDefault();
    onNavigate(PAGE_KEYS[next]);
    document.querySelectorAll<HTMLButtonElement>('.navrail__item')[next]?.focus();
  };

  return (
    <aside className="navrail">
      <div className="navrail__caption" aria-hidden="true">
        {t('nav_caption')}
      </div>
      <nav className="navrail__nav" aria-label={t('nav_label')} onKeyDown={onNavKeyDown}>
        {NAV_ITEMS.map((item) => (
          <button
            key={item.key}
            type="button"
            data-page={item.key}
            className={active === item.key ? 'navrail__item navrail__item--active' : 'navrail__item'}
            aria-current={active === item.key ? 'page' : undefined}
            tabIndex={active === item.key ? 0 : -1}
            onClick={() => onNavigate(item.key)}
          >
            <span className="navrail__icon" aria-hidden="true">
              {item.icon}
            </span>
            <span className="navrail__label">{t(item.labelKey)}</span>
          </button>
        ))}
      </nav>

      <div className="navrail__foot">
        <Select
          size="small"
          value={lang}
          aria-label={t('language')}
          style={{ width: '100%' }}
          onChange={handleLanguage}
          options={[
            { value: 'en', label: 'English' },
            { value: 'zh', label: '简体中文' },
          ]}
        />
        <div className="navrail__foot-row">
          <Button
            type="text"
            className="theme-toggle"
            aria-label={t(themeMode === 'light' ? 'theme_dark' : 'theme_light')}
            title={t(themeMode === 'light' ? 'theme_dark' : 'theme_light')}
            icon={themeMode === 'light' ? <MoonOutlined /> : <SunOutlined />}
            onClick={onToggleTheme}
          />
          <Button
            danger
            className="navrail__exit"
            icon={<PoweroffOutlined />}
            loading={exiting}
            onClick={handleExit}
          >
            {t('exit')}
          </Button>
        </div>
      </div>
    </aside>
  );
}
