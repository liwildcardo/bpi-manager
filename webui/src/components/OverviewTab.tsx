/**
 * Overview page (集群总览): the fleet-wide at-a-glance view.
 *
 *   - statistics: online devices X/Y, total virtual clients, simulating
 *     devices;
 *   - recent events: the newest lines of the shared log buffer (`useFleet()
 *     .logs`, the same data the bottom console shows), device-tagged;
 *   - quick actions: jump to the Devices page or the Monitor page;
 *   - a reserved K3 trace-band slot at the top (filled by Task 12 with the
 *     live client traces; today it renders a quiet placeholder).
 *
 * Empty / loading / error states mirror the shell placeholder so the page
 * never shows fake zeros while the first fleet-state fetch is still running.
 */

import { useMemo } from 'react';
import { ArrowRightOutlined, HddOutlined, LineChartOutlined } from '@ant-design/icons';
import { useFleet } from '../fleet-context';
import { useI18n } from '../i18n';
import { formatLogTime } from '../format';
import Panel from './Panel';
import type { PageKey } from './NavRail';

/** How many of the newest log lines the overview streams. */
const RECENT_EVENT_LIMIT = 12;

export interface OverviewTabProps {
  onNavigate: (page: PageKey) => void;
}

export default function OverviewTab({ onNavigate }: OverviewTabProps): JSX.Element {
  const { t } = useI18n();
  const { fleet, logs, clientCounts, simRunning, loading, error, refresh } = useFleet();

  const devices = fleet.devices;
  const total = devices.length;
  const online = devices.filter((d) => d.online || d.connected).length;
  const clientTotal = devices.reduce((sum, d) => sum + (clientCounts[d.id] ?? 0), 0);
  const simCount = devices.filter((d) => d.connected && simRunning[d.id]).length;

  const nameById = useMemo(
    () => new Map(devices.map((d) => [d.id, d.name || d.host || d.id])),
    [devices]
  );
  // Newest first: the most recent event is the one worth seeing without
  // scrolling; the full chronological tape stays in the bottom console.
  const recent = useMemo(() => logs.slice(-RECENT_EVENT_LIMIT).reverse(), [logs]);

  return (
    <div className="page page--overview" data-page="overview">
      <header className="page-head">
        <h1 className="page-head__title">{t('nav_overview')}</h1>
        <span className="page-head__rule" aria-hidden="true" />
      </header>

      {loading && total === 0 ? (
        <div className="page-empty page-empty--loading" role="status" aria-live="polite">
          <p className="page-empty__text">{t('shell_loading')}</p>
        </div>
      ) : error && total === 0 ? (
        <div className="page-empty page-empty--error" role="alert">
          <p className="page-empty__text">{t('shell_load_failed', { error })}</p>
          <button type="button" className="btn-amber" onClick={() => void refresh()}>
            {t('refresh')}
          </button>
        </div>
      ) : total === 0 ? (
        <div className="page-empty" data-overview-empty="1">
          <p className="page-empty__text">{t('empty_no_devices')}</p>
          <button type="button" className="btn-amber" onClick={() => onNavigate('devices')}>
            {t('empty_go_devices')}
          </button>
        </div>
      ) : (
        <>
          {/* Task 12 replaces this placeholder with the K3 fleet trace band. */}
          <section
            className="ov-band"
            data-k3-band="placeholder"
            aria-label={t('ov_band_title')}
          >
            <span className="ov-band__title">{t('ov_band_title')}</span>
            <span className="ov-band__rule" aria-hidden="true" />
            <span className="ov-band__hint">{t('ov_band_placeholder')}</span>
          </section>

          <section className="ov-stats" aria-label={t('nav_overview')}>
            <article
              className={online > 0 ? 'ov-stat ov-stat--online' : 'ov-stat'}
              data-stat="online"
            >
              <span className="ov-stat__label">{t('ov_online_label')}</span>
              <span className="ov-stat__value mono">
                <span data-stat-value="online">{online}</span>
                <span className="ov-stat__slash" aria-hidden="true">
                  /
                </span>
                <span data-stat-value="total">{total}</span>
              </span>
              <span className="ov-stat__hint">{t('ov_online_hint')}</span>
            </article>

            <article
              className={clientTotal > 0 ? 'ov-stat ov-stat--clients' : 'ov-stat'}
              data-stat="clients"
            >
              <span className="ov-stat__label">{t('ov_clients_label')}</span>
              <span className="ov-stat__value mono" data-stat-value="clients">
                {clientTotal}
              </span>
              <span className="ov-stat__hint">{t('ov_clients_hint')}</span>
            </article>

            <article className={simCount > 0 ? 'ov-stat ov-stat--sim' : 'ov-stat'} data-stat="sim">
              <span className="ov-stat__label">{t('ov_sim_label')}</span>
              <span className="ov-stat__value mono" data-stat-value="sim">
                {simCount}
              </span>
              <span className="ov-stat__hint">{t('ov_sim_hint')}</span>
            </article>
          </section>

          <div className="ov-grid">
            <Panel
              title={t('ov_recent_events')}
              meta={
                logs.length > 0 ? (
                  <span className="mono">
                    {t('ov_events_meta', { shown: recent.length, total: logs.length })}
                  </span>
                ) : undefined
              }
            >
              {recent.length === 0 ? (
                <p className="ov-events__empty">{t('ov_events_empty')}</p>
              ) : (
                <ul className="ov-events" data-overview-events="1">
                  {recent.map((log) => {
                    const label = log.device_id
                      ? (nameById.get(log.device_id) ?? log.device_id.slice(0, 8))
                      : t('flog_global');
                    return (
                      <li
                        key={log.id}
                        className={`ov-event ov-event--${log.level.toLowerCase()}`}
                        data-event-device={log.device_id ?? 'global'}
                      >
                        <span className="ov-event__time mono">{formatLogTime(log.ts)}</span>
                        <span className="ov-event__level mono">{log.level}</span>
                        <span
                          className={
                            log.device_id
                              ? 'ov-event__device'
                              : 'ov-event__device ov-event__device--global'
                          }
                          title={log.device_id ?? undefined}
                        >
                          {label}
                        </span>
                        <span className="ov-event__text">{log.text}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Panel>

            <Panel title={t('ov_quick')}>
              <div className="ov-quick">
                <button
                  type="button"
                  className="ov-quick__btn"
                  data-action="ov-go-devices"
                  onClick={() => onNavigate('devices')}
                >
                  <span className="ov-quick__icon" aria-hidden="true">
                    <HddOutlined />
                  </span>
                  <span className="ov-quick__text">
                    <span className="ov-quick__title">{t('ov_quick_devices')}</span>
                    <span className="ov-quick__desc">{t('ov_quick_devices_hint')}</span>
                  </span>
                  <ArrowRightOutlined className="ov-quick__arrow" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  className="ov-quick__btn"
                  data-action="ov-go-monitor"
                  onClick={() => onNavigate('monitor')}
                >
                  <span className="ov-quick__icon" aria-hidden="true">
                    <LineChartOutlined />
                  </span>
                  <span className="ov-quick__text">
                    <span className="ov-quick__title">{t('ov_quick_monitor')}</span>
                    <span className="ov-quick__desc">{t('ov_quick_monitor_hint')}</span>
                  </span>
                  <ArrowRightOutlined className="ov-quick__arrow" aria-hidden="true" />
                </button>
              </div>
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
