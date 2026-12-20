/**
 * Monitor client detail table (Task 12, design spec §5.6).
 *
 * One row per client with a sample in the 30-minute window: device, client
 * badge + iface, state chip, negotiated tx rate, RSSI, latency (WAN + DUT),
 * three connectivity cells (DUT / WAN / DNS → ✓ / ✗ / —), cumulative traffic
 * and a 30-minute throughput sparkline. Clicking a row (or its chevron) opens
 * that client's larger history charts.
 *
 * Scaling: the table is virtualised with fixed row heights, a measured
 * expanded-row height and top/bottom spacer rows. At the design point
 * (≤10 devices × ≤20 clients) only the visible window plus a small overscan
 * is rendered, and the threshold / row count is exposed via `data-mon-virtual`
 * for the >200-row case. Sticky header, keyboard-accessible expand buttons,
 * horizontal scroll below the minimum width.
 */

import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type UIEvent,
} from 'react';
import { RightOutlined } from '@ant-design/icons';
import { useFleet } from '../fleet-context';
import { formatLogTime } from '../format';
import { useI18n } from '../i18n';
import {
  MONITOR_CHART_MAX_POINTS,
  formatBytes,
  formatLinkRate,
  formatMbps,
  formatMs,
  formatPercent,
  healthColor,
  monitorClientLabel,
  rttSeries,
  sampleStateKey,
  throughputSeries,
  wanLossSeries,
  type ClientMonitorRow,
  type LinkState,
} from '../monitor-data';
import DeviceTag, { deviceLabel } from './DeviceTag';
import StatusChip, { type ChipTone } from './StatusChip';
import LineChart from './charts/LineChart';
import Sparkline from './charts/Sparkline';

/** Must match the CSS heights in the Task 12 monitor stylesheet. */
const HEADER_HEIGHT = 36;
const ROW_HEIGHT = 46;
const DEFAULT_DETAIL_HEIGHT = 268;
const VIEWPORT_MAX = 560;
const OVERSCAN_PX = 184;
const VIRTUAL_THRESHOLD = 200;
const COLUMN_COUNT = 10;

export interface MonitorClientTableProps {
  /** Non-empty, already ordered by scope → client type → index. */
  rows: readonly ClientMonitorRow[];
  /** Identity of the current scope; resets scroll + expanded row on change. */
  scopeKey: string;
}

function stateTone(state: string): ChipTone {
  if (state === 'online') return 'ok';
  if (state === 'offline') return 'warn';
  if (state === 'disconnect') return 'bad';
  return 'neutral';
}

function connWordKey(state: LinkState): string {
  if (state === 'ok') return 'mon_conn_ok';
  if (state === 'fail') return 'mon_conn_fail';
  return 'mon_conn_unknown';
}

function connMark(state: LinkState): string {
  if (state === 'ok') return '✓';
  if (state === 'fail') return '✗';
  return '—';
}

function ConnBadge({ label, state }: { label: string; state: LinkState }): JSX.Element {
  const { t } = useI18n();
  const word = t(connWordKey(state));
  return (
    <span className={`mon-conn__cell mon-conn__cell--${state}`} title={`${label}: ${word}`}>
      <span className="mon-conn__label" aria-hidden="true">
        {label}
      </span>
      <span className="mon-conn__mark" aria-hidden="true">
        {connMark(state)}
      </span>
      <span className="sr-only">{`${label}: ${word}`}</span>
    </span>
  );
}

interface ClientDetailProps {
  row: ClientMonitorRow;
  detailRef: (node: HTMLDivElement | null) => void;
}

/** Expanded history: identity + latest readings + two larger charts. */
function ClientDetail({ row, detailRef }: ClientDetailProps): JSX.Element {
  const { t } = useI18n();
  const { device } = useFleet();
  const latest = row.latest;
  const clientName = monitorClientLabel(row);
  const deviceName = deviceLabel(device(row.device_id), row.device_id);
  const clientWord =
    row.client_type === 'wireless' ? t('sim_client_type_wireless') : t('sim_client_type_wired');
  const rx = throughputSeries(row.history, 'rx');
  const tx = throughputSeries(row.history, 'tx');
  const wanRtt = rttSeries(row.history, 'wan');
  const dutRtt = rttSeries(row.history, 'dut');
  const loss = wanLossSeries(row.history);
  const dnsValue =
    latest.dns_ok === null
      ? '—'
      : `${latest.dns_ok ? '✓' : '✗'}${latest.dns_ms !== null ? ` · ${formatMs(latest.dns_ms)}` : ''}`;
  const httpValue =
    latest.http_code === null
      ? '—'
      : `${Math.round(latest.http_code)}${latest.http_ms !== null ? ` · ${formatMs(latest.http_ms)}` : ''}`;
  const identity = `${deviceName} · ${clientName}`;

  return (
    <div className="mon-detail" ref={detailRef} data-mon-detail={row.key}>
      <div className="mon-detail__head">
        <div className="mon-detail__ident">
          <span className={`mon-client__badge mon-client__badge--${row.client_type}`}>{clientName}</span>
          <span className="mon-detail__name">{deviceName}</span>
          <span className="mon-detail__sub mono">
            {clientWord} #{row.index} · {row.iface || '—'} · {row.ip || '—'} · {row.mac || '—'}
          </span>
        </div>
        <span className="mon-detail__time mono">
          {t('mon_detail_last', { time: formatLogTime(latest.ts) })}
        </span>
      </div>

      <dl className="mon-detail__stats">
        <div className="mon-detail__stat">
          <dt>{t('mon_col_rate')}</dt>
          <dd className="mono">{formatLinkRate(latest.tx_rate)}</dd>
        </div>
        <div className="mon-detail__stat">
          <dt>{t('mon_stat_throughput')}</dt>
          <dd className="mono" data-mon-detail-throughput="1">
            {formatMbps(row.throughputMbps)}
          </dd>
        </div>
        <div className="mon-detail__stat">
          <dt>{t('mon_stat_dut_rtt')}</dt>
          <dd className="mono">{formatMs(latest.ping_dut_rtt)}</dd>
        </div>
        <div className="mon-detail__stat">
          <dt>{t('mon_stat_wan_rtt')}</dt>
          <dd className="mono">{formatMs(latest.ping_wan_rtt)}</dd>
        </div>
        <div className="mon-detail__stat">
          <dt>{t('mon_stat_wan_loss')}</dt>
          <dd className="mono">
            {latest.ping_wan_loss === null ? '—' : formatPercent(latest.ping_wan_loss * 100)}
          </dd>
        </div>
        <div className="mon-detail__stat">
          <dt>DNS</dt>
          <dd className="mono">{dnsValue}</dd>
        </div>
        <div className="mon-detail__stat">
          <dt>HTTP</dt>
          <dd className="mono">{httpValue}</dd>
        </div>
        <div className="mon-detail__stat">
          <dt>{t('mon_col_traffic')}</dt>
          <dd className="mono">{formatBytes(row.totalBytes)}</dd>
        </div>
      </dl>

      <div className="mon-detail__charts">
        <div className="mon-detail__chart">
          <div className="mon-detail__chart-title">{t('mon_detail_rx_chart')}</div>
          <LineChart
            series={[
              { key: 'rx', label: t('mon_series_rx'), color: 'var(--cyan)', points: rx, area: true },
              { key: 'tx', label: t('mon_series_tx'), color: 'var(--amber)', points: tx },
            ]}
            height={132}
            maxPoints={MONITOR_CHART_MAX_POINTS}
            yMin={0}
            ariaLabel={`${identity} · ${t('mon_detail_rx_chart')}`}
            emptyText={t('mon_no_data')}
          />
        </div>
        <div className="mon-detail__chart">
          <div className="mon-detail__chart-title">{t('mon_detail_latency_chart')}</div>
          <LineChart
            series={[
              { key: 'wan', label: t('mon_series_wan_rtt'), color: 'var(--cyan)', points: wanRtt },
              { key: 'dut', label: t('mon_series_dut_rtt'), color: 'var(--amber)', points: dutRtt },
              {
                key: 'loss',
                label: t('mon_series_wan_loss'),
                color: 'var(--red)',
                points: loss,
                axis: 'right',
                dashed: true,
              },
            ]}
            height={132}
            maxPoints={MONITOR_CHART_MAX_POINTS}
            yMin={0}
            yRightMin={0}
            yRightMax={100}
            yRightFormat={(value) => `${Math.round(value)}%`}
            ariaLabel={`${identity} · ${t('mon_detail_latency_chart')}`}
            emptyText={t('mon_no_data')}
          />
        </div>
      </div>
    </div>
  );
}

export default function MonitorClientTable({ rows, scopeKey }: MonitorClientTableProps): JSX.Element {
  const { t } = useI18n();
  const { device } = useFleet();
  const [expandedKey, setExpandedKey] = useState<string | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [detailHeight, setDetailHeight] = useState(DEFAULT_DETAIL_HEIGHT);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const observerRef = useRef<ResizeObserver | null>(null);

  const toggleRow = useCallback((key: string) => {
    setExpandedKey((prev) => (prev === key ? null : key));
  }, []);

  // Reset on scope change: collapse the detail row and return to the top.
  useEffect(() => {
    setExpandedKey(null);
    setScrollTop(0);
    setDetailHeight(DEFAULT_DETAIL_HEIGHT);
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
  }, [scopeKey]);

  // A client that vanished (e.g. its VIF was deleted) cannot stay expanded.
  useEffect(() => {
    if (expandedKey && !rows.some((row) => row.key === expandedKey)) setExpandedKey(null);
  }, [rows, expandedKey]);

  useEffect(
    () => () => {
      observerRef.current?.disconnect();
      observerRef.current = null;
    },
    []
  );

  // Measure the expanded row so the virtual spacers stay exact even when the
  // detail charts wrap on a narrow window.
  const detailRef = useCallback((node: HTMLDivElement | null) => {
    observerRef.current?.disconnect();
    observerRef.current = null;
    if (!node) return;
    const measure = () => {
      const next = Math.max(80, Math.ceil(node.getBoundingClientRect().height));
      setDetailHeight((prev) => (Math.abs(prev - next) <= 1 ? prev : next));
    };
    measure();
    if (typeof ResizeObserver !== 'undefined') {
      observerRef.current = new ResizeObserver(measure);
      observerRef.current.observe(node);
    }
  }, []);

  const expandedIndex = useMemo(
    () => (expandedKey ? rows.findIndex((row) => row.key === expandedKey) : -1),
    [rows, expandedKey]
  );

  const heights = useMemo(
    () => rows.map((_, index) => ROW_HEIGHT + (index === expandedIndex ? detailHeight : 0)),
    [rows, expandedIndex, detailHeight]
  );

  const offsets = useMemo(() => {
    const list: number[] = new Array(rows.length);
    let total = 0;
    for (let i = 0; i < rows.length; i += 1) {
      list[i] = total;
      total += heights[i];
    }
    return { list, total };
  }, [rows.length, heights]);

  const viewportHeight = Math.min(VIEWPORT_MAX, HEADER_HEIGHT + offsets.total);
  const maxScroll = Math.max(0, HEADER_HEIGHT + offsets.total - viewportHeight);
  const effectiveScrollTop = Math.min(Math.max(0, scrollTop), maxScroll);
  const rowViewport = Math.max(ROW_HEIGHT, viewportHeight - HEADER_HEIGHT);

  const range = useMemo(() => {
    if (rows.length === 0) return { first: 0, last: -1, topPad: 0, bottomPad: 0 };
    const startY = effectiveScrollTop;
    const endY = effectiveScrollTop + rowViewport;
    let first = 0;
    while (first < rows.length && offsets.list[first] + heights[first] <= startY - OVERSCAN_PX) {
      first += 1;
    }
    let last = rows.length - 1;
    while (last >= 0 && offsets.list[last] >= endY + OVERSCAN_PX) last -= 1;
    if (first > last) return { first: 0, last: -1, topPad: 0, bottomPad: 0 };
    const topPad = offsets.list[first];
    const bottomPad = offsets.total - (offsets.list[last] + heights[last]);
    return { first, last, topPad, bottomPad };
  }, [rows.length, heights, offsets, effectiveScrollTop, rowViewport]);

  const onScroll = useCallback((event: UIEvent<HTMLDivElement>) => {
    setScrollTop(event.currentTarget.scrollTop);
  }, []);

  const visibleRows = range.last >= range.first ? rows.slice(range.first, range.last + 1) : [];
  const virtual = rows.length > VIRTUAL_THRESHOLD;

  return (
    <div className="mon-table__wrap">
      <div
        className="mon-table__scroll"
        ref={scrollRef}
        onScroll={onScroll}
        style={{ maxHeight: VIEWPORT_MAX }}
        data-mon-scroll="1"
      >
        <table
          className="mon-table"
          data-mon-table="1"
          data-mon-total-rows={rows.length}
          data-mon-virtual={virtual ? '1' : undefined}
          data-mon-rendered-rows={visibleRows.length}
        >
          <caption className="sr-only">{t('mon_table_title')}</caption>
          <colgroup>
            <col style={{ width: 146 }} />
            <col style={{ width: 132 }} />
            <col style={{ width: 78 }} />
            <col style={{ width: 92 }} />
            <col style={{ width: 68 }} />
            <col style={{ width: 110 }} />
            <col style={{ width: 146 }} />
            <col style={{ width: 100 }} />
            <col style={{ width: 104 }} />
            <col style={{ width: 32 }} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">{t('clients_col_device')}</th>
              <th scope="col">{t('mon_col_client')}</th>
              <th scope="col">{t('mon_col_state')}</th>
              <th scope="col">{t('mon_col_rate')}</th>
              <th scope="col">{t('mon_col_rssi')}</th>
              <th scope="col">{t('mon_col_latency')}</th>
              <th scope="col">{t('mon_col_conn')}</th>
              <th scope="col">{t('mon_col_traffic')}</th>
              <th scope="col">{t('mon_col_spark')}</th>
              <th scope="col" className="mon-table__expand-head">
                <span className="sr-only">{t('mon_col_expand')}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {range.topPad > 0 ? (
              <tr className="mon-spacer" aria-hidden="true">
                <td colSpan={COLUMN_COUNT} style={{ height: range.topPad }} />
              </tr>
            ) : null}

            {visibleRows.map((row, offset) => {
              const index = range.first + offset;
              const expanded = expandedKey === row.key;
              const stateKey = sampleStateKey(row.state);
              const stateLabel = stateKey ? t(stateKey) : t('mon_state_unknown');
              const sparkPoints = throughputSeries(row.history, 'total');
              const hasSpark = row.history.some(
                (sample) => sample.rx_bps !== null || sample.tx_bps !== null
              );
              const hasLatency =
                row.latest.ping_wan_rtt !== null || row.latest.ping_dut_rtt !== null;
              const sparkLabel = `${deviceLabel(device(row.device_id), row.device_id)} ${monitorClientLabel(row)} · ${t('mon_col_spark')}`;
              const detailId = `mon-detail-${index}`;
              return (
                <Fragment key={row.key}>
                  <tr
                    className={expanded ? 'mon-row mon-row--open' : 'mon-row'}
                    data-mon-row={row.key}
                    data-mon-device={row.device_id}
                    data-mon-client={monitorClientLabel(row)}
                    data-mon-row-index={index}
                    data-mon-expanded={expanded ? '1' : undefined}
                    data-mon-health={row.health}
                    onClick={(event) => {
                      const target = event.target as HTMLElement | null;
                      if (target && target.closest('button, a, input, select, textarea')) return;
                      toggleRow(row.key);
                    }}
                  >
                    <td>
                      <DeviceTag deviceId={row.device_id} />
                    </td>
                    <td>
                      <span className="mon-client">
                        <span className={`mon-client__badge mon-client__badge--${row.client_type}`}>
                          {monitorClientLabel(row)}
                        </span>
                        <span
                          className="mon-client__iface mono"
                          title={`${row.iface || '—'} · ${row.ip || '—'} · ${row.mac || '—'}`}
                        >
                          {row.iface || '—'}
                        </span>
                      </span>
                    </td>
                    <td>
                      <StatusChip tone={stateTone(row.state)}>{stateLabel}</StatusChip>
                    </td>
                    <td>
                      <span
                        className="mon-rate"
                        title={
                          row.client_type === 'wired'
                            ? formatLinkRate(row.latest.tx_rate)
                            : `TX ${formatLinkRate(row.latest.tx_rate)} · RX ${formatLinkRate(row.latest.rx_rate)}`
                        }
                      >
                        <span className="mon-rate__value mono">
                          {formatLinkRate(row.latest.tx_rate)}
                        </span>
                        {row.latest.rx_rate !== null ? (
                          <span className="mon-rate__sub mono">
                            RX {formatLinkRate(row.latest.rx_rate)}
                          </span>
                        ) : null}
                      </span>
                    </td>
                    <td className="mono">
                      {row.latest.rssi === null ? (
                        <span className="mon-muted">—</span>
                      ) : (
                        `${Math.round(row.latest.rssi)} dBm`
                      )}
                    </td>
                    <td>
                      {hasLatency ? (
                        <span className="mon-lat">
                          <span className="mon-lat__row">
                            <span className="mon-lat__tag">{t('mon_conn_wan')}</span>
                            <span className="mon-lat__val mono">
                              {formatMs(row.latest.ping_wan_rtt)}
                            </span>
                          </span>
                          <span className="mon-lat__row">
                            <span className="mon-lat__tag">DUT</span>
                            <span className="mon-lat__val mono">
                              {formatMs(row.latest.ping_dut_rtt)}
                            </span>
                          </span>
                        </span>
                      ) : (
                        <span className="mon-muted">—</span>
                      )}
                    </td>
                    <td>
                      <span className="mon-conn">
                        <ConnBadge label={t('mon_conn_dut')} state={row.dut} />
                        <ConnBadge label={t('mon_conn_wan')} state={row.wan} />
                        <ConnBadge label={t('mon_conn_dns')} state={row.dns} />
                      </span>
                    </td>
                    <td className="mono">
                      {row.totalBytes === null ? (
                        <span className="mon-muted">—</span>
                      ) : (
                        formatBytes(row.totalBytes)
                      )}
                    </td>
                    <td>
                      {hasSpark ? (
                        <Sparkline
                          points={sparkPoints}
                          color={healthColor(row.health)}
                          width={96}
                          height={24}
                          maxPoints={60}
                          ariaLabel={sparkLabel}
                        />
                      ) : (
                        <span className="mon-muted">—</span>
                      )}
                    </td>
                    <td className="mon-table__expand-cell">
                      <button
                        type="button"
                        className="mon-expand-btn"
                        aria-expanded={expanded}
                        aria-controls={expanded ? detailId : undefined}
                        aria-label={expanded ? t('mon_row_collapse') : t('mon_row_expand')}
                        title={expanded ? t('mon_row_collapse') : t('mon_row_expand')}
                        onClick={(event) => {
                          event.stopPropagation();
                          toggleRow(row.key);
                        }}
                        data-mon-expand={row.key}
                      >
                        <RightOutlined
                          className={
                            expanded
                              ? 'mon-expand-btn__icon mon-expand-btn__icon--open'
                              : 'mon-expand-btn__icon'
                          }
                          aria-hidden="true"
                        />
                      </button>
                    </td>
                  </tr>
                  {expanded ? (
                    <tr
                      className="mon-detail-row"
                      id={detailId}
                      data-mon-detail-row={row.key}
                      data-mon-expanded="1"
                    >
                      <td colSpan={COLUMN_COUNT}>
                        <ClientDetail row={row} detailRef={detailRef} />
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}

            {range.bottomPad > 0 ? (
              <tr className="mon-spacer" aria-hidden="true">
                <td colSpan={COLUMN_COUNT} style={{ height: range.bottomPad }} />
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </div>
  );
}
