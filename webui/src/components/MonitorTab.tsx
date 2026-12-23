/**
 * Monitor page (监控) — scope-aware live charts + client detail + settings
 * (Task 12, design spec §5.6).
 *
 * Data: `useMonitorSamples(scopedIds)` seeds the last 30 minutes of history for
 * the in-scope devices and appends live SSE `monitor` batches. Everything on
 * the page derives from that one store, filtered to the current scope:
 *
 *   - 公网时延 / 丢包: mean WAN RTT (ms, left axis) + mean WAN loss (%, right);
 *   - 连通健康度: share of measured clients whose latest reading has BOTH the
 *     DUT and WAN links up (`loss < 1`), with the per-link breakdown and history;
 *   - the two charts stack vertically, each spanning its own full-width row;
 *   - client detail table + row-expanded history charts;
 *   - monitor settings (targets + interval) via apiGet/apiSetMonitorConfig.
 *
 * Empty / loading / error states cover: fleet state loading, no devices, empty
 * scope (device chips + settings), history loading, history error with retry,
 * and "no monitor data yet".
 */

import { useEffect, useMemo, useState } from 'react';
import { ReloadOutlined } from '@ant-design/icons';
import { Button } from 'antd';
import { useFleet } from '../fleet-context';
import { apiGetMonitorConfig, type MonitorConfig } from '../fleet-api';
import { useI18n } from '../i18n';
import {
  MONITOR_CHART_MAX_POINTS,
  aggregateMonitor,
  buildClientRows,
  formatHealthRate,
  formatMs,
  formatPercent,
  type HealthSummary,
} from '../monitor-data';
import { useMonitorSamples } from '../use-monitor-samples';
import DeviceTag from './DeviceTag';
import MonitorClientTable from './MonitorClientTable';
import MonitorConfigPanel from './MonitorConfigPanel';
import Panel from './Panel';
import LineChart from './charts/LineChart';
import type { PageKey } from './NavRail';

export interface MonitorTabProps {
  onNavigate: (page: PageKey) => void;
}

function segmentWidth(count: number, total: number): string {
  return `${total > 0 ? (count / total) * 100 : 0}%`;
}

export default function MonitorTab({ onNavigate }: MonitorTabProps): JSX.Element {
  const { t } = useI18n();
  const { fleet, scoped, toggle, loading, error, refresh } = useFleet();

  const scopedIds = useMemo(() => scoped.map((d) => d.id), [scoped]);
  const scopeKey = scopedIds.join('\u0001');
  const scopedSet = useMemo(() => new Set(scopedIds), [scopeKey]);
  const { samples, loading: monitorLoading, error: historyError, inventoryIncomplete, reload } =
    useMonitorSamples(scopedIds);
  const monitorError = historyError
    ? t('mon_load_failed', { error: historyError })
    : inventoryIncomplete ? t('mon_inventory_incomplete') : null;

  // Which probes are configured: DNS and HTTP can be switched off by leaving
  // the field empty ("留空 = 不探测"). An unconfigured probe has no readings,
  // so its connectivity line must not be drawn as a permanent 0 %.
  const [monitorConfig, setMonitorConfig] = useState<MonitorConfig | null>(null);
  useEffect(() => {
    let live = true;
    void apiGetMonitorConfig()
      .then((cfg) => {
        if (live) setMonitorConfig(cfg);
      })
      .catch(() => {
        /* leave the default: show all four lines */
      });
    return () => {
      live = false;
    };
  }, []);
  const dnsProbeEnabled = monitorConfig === null || Boolean(monitorConfig.targets.dns.trim());
  const httpProbeEnabled =
    monitorConfig === null || Boolean(monitorConfig.targets.http_url.trim());

  // The hook already drops out-of-scope rows on scope change; filtering here
  // too guarantees a single render never aggregates a device that just left.
  const scopedSamples = useMemo(
    () => samples.filter((sample) => scopedSet.has(sample.device_id)),
    [samples, scopedSet]
  );
  const aggregate = useMemo(() => aggregateMonitor(scopedSamples), [scopedSamples]);
  const rows = useMemo(
    () => buildClientRows(scopedSamples, scopedIds),
    [scopedSamples, scopedIds]
  );

  const hasDevices = fleet.devices.length > 0;
  const hasRows = scopedSamples.length > 0;
  const summary: HealthSummary = aggregate.summary;
  const measuredClients = summary.total - summary.unknown;
  const healthCaption = measuredClients > 0
    ? t('mon_health_ok_count', { ok: summary.ok, measured: measuredClients, total: summary.total })
    : t(summary.total > 0 ? 'mon_health_unknown' : 'mon_health_no_clients');
  const chartEmptyText =
    monitorLoading && !hasRows ? t('mon_loading') : t('mon_no_data');
  const healthBarAria = t('mon_health_bar_aria', {
    ok: summary.ok,
    dut: summary.dutOnly,
    wan: summary.wanBroken,
    unknown: summary.unknown,
    total: summary.total,
  });

  // ── Page content states ──
  let content: JSX.Element;
  if (loading && !hasDevices) {
    content = (
      <div className="page-empty page-empty--loading" role="status" aria-live="polite">
        <p className="page-empty__text">{t('shell_loading')}</p>
      </div>
    );
  } else if (error && !hasDevices) {
    content = (
      <div className="page-empty page-empty--error" role="alert">
        <p className="page-empty__text">{t('shell_load_failed', { error })}</p>
        <button type="button" className="btn-amber" onClick={() => void refresh()}>
          {t('refresh')}
        </button>
      </div>
    );
  } else if (!hasDevices) {
    content = (
      <div className="page-empty" data-mon-no-devices="1">
        <p className="page-empty__text">{t('empty_no_devices')}</p>
        <button type="button" className="btn-amber" onClick={() => onNavigate('devices')}>
          {t('empty_go_devices')}
        </button>
      </div>
    );
  } else if (scoped.length === 0) {
    content = (
      <>
        <div className="clients__empty-scope" data-mon-scope-empty="1">
          <p className="clients__hint-text">{t('clients_scope_empty')}</p>
          <div className="clients__chips">
            {fleet.devices.map((d) => (
              <button
                key={d.id}
                type="button"
                className="clients__chip"
                data-add-channel={d.id}
                onClick={() => toggle(d.id)}
                title={t('scope_add')}
              >
                <DeviceTag deviceId={d.id} />
                <span className="clients__chip-act">{t('scope_add')}</span>
              </button>
            ))}
          </div>
        </div>
        <MonitorConfigPanel onSaved={setMonitorConfig} />
      </>
    );
  } else {
    content = (
      <>
        {monitorError ? (
          <div className="mon__error" role="alert" data-mon-error="1">
            <span>{monitorError}</span>
            <button type="button" className="btn-amber" onClick={reload} data-mon-retry="1">
              {t('mon_retry')}
            </button>
          </div>
        ) : null}

        <section className="mon__charts" aria-label={t('mon_charts_aria')} data-mon-charts="1">
          {/* a) 公网 ping 时延 / 丢包 (RTT left axis, loss right axis in %) */}
          <div className="mon__chart" data-mon-chart="wan">
            <Panel
              title={t('mon_chart_wan')}
              meta={<span className="mono">{t('mon_window_30m')}</span>}
            >
              <div className="mon-readout">
                <span className="mon-readout__value mono" data-mon-readout="wan-rtt">
                  {formatMs(aggregate.latestWanRtt)}
                </span>
                <span className="mon-readout__label">{t('mon_stat_wan_rtt')}</span>
                <span className="mon-readout__sep" aria-hidden="true">
                  ·
                </span>
                <span className="mon-readout__value mon-readout__value--sm mono" data-mon-readout="wan-loss">
                  {aggregate.latestWanLoss === null ? '—' : formatPercent(aggregate.latestWanLoss)}
                </span>
                <span className="mon-readout__label">{t('mon_stat_wan_loss')}</span>
              </div>
              <LineChart
                series={[
                  {
                    key: 'wan_rtt',
                    label: t('mon_series_wan_rtt'),
                    color: 'var(--cyan)',
                    points: aggregate.wanRttSeries,
                  },
                  {
                    key: 'wan_loss',
                    label: t('mon_series_wan_loss'),
                    color: 'var(--red)',
                    points: aggregate.wanLossSeries,
                    axis: 'right',
                    dashed: true,
                  },
                ]}
                height={138}
                maxPoints={MONITOR_CHART_MAX_POINTS}
                yMin={0}
                yRightMin={0}
                yRightMax={100}
                yRightFormat={(value) => `${Math.round(value)}%`}
                ariaLabel={t('mon_chart_wan')}
                emptyText={chartEmptyText}
              />
            </Panel>
          </div>

          {/* b) 连通健康度 (both links up; DUT-only amber, WAN red) */}
          <div className="mon__chart" data-mon-chart="health">
            <Panel
              title={t('mon_chart_health')}
              meta={<span className="mono">{t('mon_health_meta')}</span>}
            >
              <div className="mon-health">
                <div className="mon-health__top">
                  <span
                    className="mon-health__value mono"
                    data-mon-readout="health"
                    data-mon-health-total={summary.total}
                  >
                    {formatHealthRate(summary.rate)}
                  </span>
                  <span className="mon-health__caption">{healthCaption}</span>
                </div>
                {summary.total > 0 ? (
                  <div
                    className="mon-health__bar"
                    role="img"
                    aria-label={healthBarAria}
                    data-mon-health-bar="1"
                  >
                    {summary.ok > 0 ? (
                      <span
                        className="mon-health__seg mon-health__seg--ok"
                        style={{ width: segmentWidth(summary.ok, summary.total) }}
                      />
                    ) : null}
                    {summary.dutOnly > 0 ? (
                      <span
                        className="mon-health__seg mon-health__seg--dut"
                        style={{ width: segmentWidth(summary.dutOnly, summary.total) }}
                      />
                    ) : null}
                    {summary.wanBroken > 0 ? (
                      <span
                        className="mon-health__seg mon-health__seg--wan"
                        style={{ width: segmentWidth(summary.wanBroken, summary.total) }}
                      />
                    ) : null}
                    {summary.unknown > 0 ? (
                      <span
                        className="mon-health__seg mon-health__seg--unknown"
                        style={{ width: segmentWidth(summary.unknown, summary.total) }}
                      />
                    ) : null}
                  </div>
                ) : null}
                <ul className="mon-health__legend" data-mon-health-legend="1">
                  <li>
                    <i className="mon-dot mon-dot--ok" aria-hidden="true" />
                    {t('mon_health_ok')}{' '}
                    <span className="mono" data-mon-health-ok={summary.ok}>
                      {summary.ok}
                    </span>
                  </li>
                  <li>
                    <i className="mon-dot mon-dot--dut" aria-hidden="true" />
                    {t('mon_health_dut')}{' '}
                    <span className="mono" data-mon-health-dut={summary.dutOnly}>
                      {summary.dutOnly}
                    </span>
                  </li>
                  <li>
                    <i className="mon-dot mon-dot--wan" aria-hidden="true" />
                    {t('mon_health_wan')}{' '}
                    <span className="mono" data-mon-health-wan={summary.wanBroken}>
                      {summary.wanBroken}
                    </span>
                  </li>
                  <li>
                    <i className="mon-dot mon-dot--unknown" aria-hidden="true" />
                    {t('mon_health_unknown')}{' '}
                    <span className="mono">{summary.unknown}</span>
                  </li>
                </ul>
                <p className="mon-health__hint" data-mon-health-hint="1">
                  {t('mon_health_hint')}
                </p>
                {/* The four configured probes, one line each: share of clients
                    passing DUT / WAN / DNS / HTTP per sampling round. */}
                <LineChart
                  series={[
                    {
                      key: 'dut_conn',
                      label: t('mon_series_dut_conn'),
                      color: 'var(--amber)',
                      points: aggregate.dutOkSeries,
                      strokeWidth: 2.2,
                    },
                    {
                      key: 'wan_conn',
                      label: t('mon_series_wan_conn'),
                      color: 'var(--cyan)',
                      points: aggregate.wanOkSeries,
                    },
                    ...(dnsProbeEnabled
                      ? [
                          {
                            key: 'dns_conn',
                            label: t('mon_series_dns_conn'),
                            color: 'var(--green)',
                            points: aggregate.dnsOkSeries,
                            dashed: true,
                          },
                        ]
                      : []),
                    ...(httpProbeEnabled
                      ? [
                          {
                            key: 'http_conn',
                            label: t('mon_series_http_conn'),
                            color: 'var(--dev-4)',
                            points: aggregate.httpOkSeries,
                            dashed: true,
                          },
                        ]
                      : []),
                  ]}
                  height={120}
                  maxPoints={MONITOR_CHART_MAX_POINTS}
                  yMin={0}
                  yMax={100}
                  yFormat={(value) => `${Math.round(value)}%`}
                  ariaLabel={t('mon_chart_health')}
                  emptyText={chartEmptyText}
                />
              </div>
            </Panel>
          </div>
        </section>

        <MonitorConfigPanel onSaved={setMonitorConfig} />

        <Panel
          title={t('mon_table_title')}
          meta={
            <span className="mono" data-mon-table-meta="1">
              {hasRows
                ? t('mon_table_meta', {
                    clients: rows.length,
                    devices: scoped.length,
                    samples: aggregate.totalSamples,
                  })
                : monitorLoading
                  ? t('mon_loading')
                  : t('mon_window_30m')}
            </span>
          }
        >
          {hasRows ? (
            <MonitorClientTable rows={rows} scopeKey={scopeKey} />
          ) : monitorLoading ? (
            <div className="mon-empty" role="status" data-mon-loading="1">
              <p className="mon-empty__title">{t('mon_loading')}</p>
              <p className="mon-empty__hint">{t('mon_no_data_hint')}</p>
            </div>
          ) : (
            <div className="mon-empty" data-mon-empty="1">
              <p className="mon-empty__title">{t('mon_no_data')}</p>
              <p className="mon-empty__hint">{t('mon_no_data_hint')}</p>
            </div>
          )}
        </Panel>
      </>
    );
  }

  return (
    <div className="page page--monitor" data-page="monitor">
      <header className="page-head">
        <h1 className="page-head__title">{t('nav_monitor')}</h1>
        <span className="page-head__rule" aria-hidden="true" />
        {hasDevices ? (
          <span className="page-head__count" data-mon-count="1">
            {t('mon_head_count', { clients: rows.length, devices: scoped.length })}
          </span>
        ) : null}
        {hasDevices && scoped.length > 0 ? (
          <div className="page-head__actions">
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={monitorLoading && hasRows}
              onClick={reload}
              data-action="mon-refresh"
              title={t('mon_refresh_hint')}
            >
              {t('refresh')}
            </Button>
          </div>
        ) : null}
      </header>
      {content}
    </div>
  );
}
