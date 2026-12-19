/**
 * Top bar: brand, the scope-level actions (fleet simulation start/stop, log
 * export), the online counter and the clock.
 *
 * Task 8 renders the actions as navigation shortcuts (the real fleet-sim
 * orchestration and export wiring land in Tasks 11 / 13): 全群仿真 opens the
 * simulation page, 导出日志 opens the logs page, and 停止 is disabled because no
 * fleet simulation can be running yet.
 */

import { useEffect, useState } from 'react';
import { useFleet } from '../fleet-context';
import { useI18n } from '../i18n';
import type { PageKey } from './NavRail';

interface TopBarProps {
  onNavigate: (page: PageKey) => void;
}

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function formatClock(date: Date): string {
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

export default function TopBar({ onNavigate }: TopBarProps): JSX.Element {
  const { t } = useI18n();
  const { fleet } = useFleet();
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);

  const total = fleet.devices.length;
  const online = fleet.devices.filter((d) => d.online || d.connected).length;

  return (
    <header className="topbar">
      <div className="topbar__brand">
        <span className="topbar__mark" aria-hidden="true" />
        <span className="topbar__brand-text">
          BPI <span className="topbar__brand-dot" aria-hidden="true">·</span> FLEET
        </span>
      </div>

      <div className="topbar__actions" role="group" aria-label={t('top_actions_label')}>
        <button
          type="button"
          className="topbar__btn topbar__btn--primary"
          data-action="fleet-sim-start"
          onClick={() => onNavigate('simulation')}
          title={t('top_go_simulation')}
        >
          {t('top_sim_start')}
        </button>
        <button
          type="button"
          className="topbar__btn"
          data-action="fleet-sim-stop"
          disabled
          title={t('top_stop_hint')}
        >
          {t('top_sim_stop')}
        </button>
        <button
          type="button"
          className="topbar__btn"
          data-action="fleet-export"
          onClick={() => onNavigate('logs')}
          title={t('top_go_logs')}
        >
          {t('top_export')}
        </button>
      </div>

      <div className="topbar__meta">
        <span className="topbar__online" title={t('top_online', { online, total })}>
          <span className="topbar__online-dot" aria-hidden="true" />
          <span className="mono">{t('top_online', { online, total })}</span>
        </span>
        <time
          className="topbar__clock mono"
          dateTime={now.toISOString()}
          title={now.toLocaleString()}
        >
          {formatClock(now)}
        </time>
      </div>
    </header>
  );
}
