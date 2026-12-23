/**
 * K3 fleet trace band — the Overview hero visual (Task 12, design spec §5.8).
 *
 * One horizontal lane per client (downsampled trace, height = client throughput
 * in Mbps, colour = health at each sample: green both links up, amber DUT-only
 * failure, red WAN failure; a hard failure while offline still draws a red /
 * amber baseline so the break is visible). Data comes from the same 30-minute
 * monitor store as the Monitor page, scoped to the current scope, and updates
 * live from SSE `monitor` batches.
 *
 * Below each device's lanes sits a clickable bracket (name/host + client
 * count) that toggles that device in scope via `useFleet().toggle`. Brackets
 * exist for every inventory device; out-of-scope devices show an "off" bracket
 * and a short hint instead of lanes. To stay fast at the design point only the
 * first N lanes per device are drawn; the rest collapse into a `+N more`
 * button (which can reveal up to 24 lanes) that calls out hidden failures.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useFleet } from '../fleet-context';
import { formatLogTime } from '../format';
import { useI18n } from '../i18n';
import {
  buildClientRows,
  buildLanePoints,
  formatMbps,
  healthColor,
  healthGlyph,
  healthLabelKey,
  monitorClientLabel,
  throughputMbps,
  type ClientMonitorRow,
  type HealthTone,
  type LanePoint,
} from '../monitor-data';
import { useMonitorSamples } from '../use-monitor-samples';
import { deviceLabel } from './DeviceTag';

const DEFAULT_LANES = 6;
const EXPANDED_LANES = 24;
const LANE_MAX_POINTS = 96;
const VIEW_W = 1000;
const VIEW_H = 20;
const LANE_TOP = 2;
const LANE_BOTTOM = 18;
const TONES: HealthTone[] = ['ok', 'dut', 'wan', 'unknown'];

interface LanePath {
  tone: HealthTone;
  d: string;
}

/**
 * Turn one lane's downsampled points into pixel paths, split by health tone so
 * an outage shows up as a red stretch of the same trace. Consecutive runs
 * share their boundary point so colour changes do not tear the line.
 */
function buildLanePaths(
  points: readonly LanePoint[],
  xMin: number,
  xMax: number,
  maxMbps: number
): LanePath[] {
  if (points.length === 0) return [];
  const span = Math.max(1e-6, xMax - xMin);
  const xOf = (x: number) => ((x - xMin) / span) * VIEW_W;
  const yOf = (value: number) =>
    LANE_BOTTOM -
    Math.min(1, Math.max(0, value / Math.max(1e-6, maxMbps))) * (LANE_BOTTOM - LANE_TOP);

  const runs: { tone: HealthTone; pts: { x: number; y: number }[] }[] = [];
  let current: { tone: HealthTone; pts: { x: number; y: number }[] } | null = null;
  let previous: { x: number; y: number } | null = null;
  for (const point of points) {
    if (point.y === null) {
      current = null;
      previous = null;
      continue;
    }
    const pixel = { x: xOf(point.x), y: yOf(point.y) };
    if (!current) {
      current = { tone: point.tone, pts: [pixel] };
      runs.push(current);
    } else if (current.tone === point.tone) {
      current.pts.push(pixel);
    } else {
      current = { tone: point.tone, pts: previous ? [previous, pixel] : [pixel] };
      runs.push(current);
    }
    previous = pixel;
  }
  return runs.map((run) => {
    if (run.pts.length === 1) {
      const p = run.pts[0];
      const x2 = p.x >= VIEW_W - 0.6 ? Math.max(0, p.x - 0.6) : p.x + 0.6;
      return {
        tone: run.tone,
        d: `M${p.x.toFixed(1)} ${p.y.toFixed(1)} L${x2.toFixed(1)} ${p.y.toFixed(1)}`,
      };
    }
    return {
      tone: run.tone,
      d: run.pts
        .map((p, index) => `${index === 0 ? 'M' : 'L'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
        .join(' '),
    };
  });
}

export default function K3Band(): JSX.Element {
  const { t } = useI18n();
  const { fleet, scoped, toggle, clientCounts } = useFleet();
  const scopedIds = useMemo(() => scoped.map((d) => d.id), [scoped]);
  const scopeKey = scopedIds.join('\u0001');
  const scopedSet = useMemo(() => new Set(scopedIds), [scopeKey]);
  const { samples, loading, error: historyError, inventoryIncomplete, reload } = useMonitorSamples(scopedIds);
  const error = historyError
    ? t('mon_load_failed', { error: historyError })
    : inventoryIncomplete ? t('mon_inventory_incomplete') : null;
  const [expandedDevices, setExpandedDevices] = useState<ReadonlySet<string>>(new Set());
  // Expanding "+N more" lanes is a view preference; drop it when the scope
  // changes so a newly added device does not inherit an old expanded state.
  useEffect(() => {
    setExpandedDevices(new Set());
  }, [scopeKey]);

  const scopedSamples = useMemo(
    () => samples.filter((sample) => scopedSet.has(sample.device_id)),
    [samples, scopedSet]
  );
  const hasRows = scopedSamples.length > 0;
  const rows = useMemo(
    () => buildClientRows(scopedSamples, scopedIds),
    [scopedSamples, scopedIds]
  );
  const rowsByDevice = useMemo(() => {
    const map = new Map<string, ClientMonitorRow[]>();
    for (const row of rows) {
      const list = map.get(row.device_id);
      if (list) list.push(row);
      else map.set(row.device_id, [row]);
    }
    return map;
  }, [rows]);

  const domain = useMemo(() => {
    let min = Infinity;
    let max = -Infinity;
    for (const sample of scopedSamples) {
      if (sample.ts < min) min = sample.ts;
      if (sample.ts > max) max = sample.ts;
    }
    if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
    if (max - min < 1) {
      const mid = (min + max) / 2;
      return { min: mid - 0.5, max: mid + 0.5 };
    }
    return { min, max };
  }, [scopedSamples]);

  // One shared throughput scale for every lane in true Mbps (the backend's
  // rx_bps/tx_bps are bytes/s; `throughputMbps` does the ×8/1e6 conversion),
  // floor 1 so a quiet fleet does not amplify noise.
  const maxMbps = useMemo(() => {
    let max = 0;
    for (const row of rows) {
      for (const sample of row.history) {
        const mbps = throughputMbps(sample);
        if (mbps !== null) max = Math.max(max, mbps);
      }
    }
    return Math.max(1, max);
  }, [rows]);

  const lanePaths = useMemo(() => {
    const map = new Map<string, LanePath[]>();
    if (!domain) return map;
    for (const row of rows) {
      const points = buildLanePoints(row.history, LANE_MAX_POINTS);
      map.set(row.key, buildLanePaths(points, domain.min, domain.max, maxMbps));
    }
    return map;
  }, [rows, domain, maxMbps]);

  const toggleExpanded = useCallback((deviceId: string) => {
    setExpandedDevices((prev) => {
      const next = new Set(prev);
      if (next.has(deviceId)) next.delete(deviceId);
      else next.add(deviceId);
      return next;
    });
  }, []);

  const meta = hasRows
    ? t('ov_band_meta', { clients: rows.length, devices: scopedIds.length })
    : t('mon_window_30m');

  return (
    <section
      className={`ov-band--k3${hasRows ? '' : ' ov-band--k3-empty'}`}
      data-k3-band="1"
      data-k3-empty={hasRows ? undefined : '1'}
      data-k3-clients={rows.length}
      data-k3-scoped={scopedIds.length}
      aria-label={t('ov_band_title')}
    >
      <header className="k3__head">
        <div className="k3__heading">
          <span className="k3__mark" aria-hidden="true" />
          <h2 className="k3__title">{t('ov_band_title')}</h2>
          <span className="k3__meta mono" data-k3-meta="1">
            {meta}
          </span>
        </div>
        <ul className="k3__legend" aria-label={t('ov_band_legend')}>
          {TONES.map((tone) => (
            <li key={tone}>
              <span className={`k3__swatch k3__swatch--${tone}`} aria-hidden="true">
                {healthGlyph(tone)}
              </span>
              {t(healthLabelKey(tone))}
            </li>
          ))}
        </ul>
      </header>

      {hasRows && domain ? (
        <div className="k3__axis" aria-hidden="true">
          <span className="k3__axis-label mono">{formatLogTime(domain.min)}</span>
          <span className="k3__axis-rule" />
          <span className="k3__axis-label mono">{formatLogTime(domain.max)}</span>
        </div>
      ) : null}

      <div className="k3__body">
        {!hasRows ? (
          loading ? (
            <p className="k3__notice" role="status" data-k3-loading="1">
              {t('mon_loading')}
            </p>
          ) : error ? (
            <div className="k3__notice k3__notice--error" role="alert" data-k3-error="1">
              <span>{error}</span>
              <button type="button" className="btn-amber" onClick={reload} data-k3-retry="1">
                {t('mon_retry')}
              </button>
            </div>
          ) : (
            <div className="k3__empty" data-k3-empty-note="1">
              <p className="k3__empty-title">{t('mon_no_data')}</p>
              <p className="k3__empty-hint">
                {scopedIds.length === 0 && fleet.devices.length > 0
                  ? t('ov_band_no_scope')
                  : t('ov_band_placeholder')}
              </p>
            </div>
          )
        ) : error ? (
          <div className="k3__notice k3__notice--error" role="alert" data-k3-error="1">
            <span>{error}</span>
            <button type="button" className="btn-amber" onClick={reload} data-k3-retry="1">
              {t('mon_retry')}
            </button>
          </div>
        ) : null}

        {fleet.devices.map((device) => {
          const inScope = scopedSet.has(device.id);
          const deviceRows = rowsByDevice.get(device.id) ?? [];
          const expanded = expandedDevices.has(device.id);
          const limit = expanded ? EXPANDED_LANES : DEFAULT_LANES;
          const visible = deviceRows.slice(0, limit);
          const hiddenRows = deviceRows.slice(limit);
          const hidden = hiddenRows.length;
          const hiddenDut = hiddenRows.filter((row) => row.health === 'dut').length;
          const hiddenWan = hiddenRows.filter((row) => row.health === 'wan').length;
          const count =
            deviceRows.length > 0 ? deviceRows.length : (clientCounts[device.id] ?? 0);
          const displayName = device.name?.trim() || device.host || device.id;
          const showHost =
            Boolean(device.name?.trim()) &&
            Boolean(device.host) &&
            device.name?.trim() !== device.host;
          return (
            <div
              key={device.id}
              className={`k3__group${inScope ? '' : ' k3__group--off'}`}
              data-k3-device={device.id}
              data-k3-in-scope={inScope ? '1' : '0'}
            >
              {inScope ? (
                visible.length > 0 && domain ? (
                  <ul
                    className="k3__lanes"
                    aria-label={t('ov_band_lanes_aria', { device: displayName })}
                  >
                    {visible.map((row) => {
                      const tone = row.health;
                      const paths = lanePaths.get(row.key) ?? [];
                      const laneLabel = monitorClientLabel(row.latest);
                      const healthLabel = t(healthLabelKey(tone));
                      const rateLabel = formatMbps(row.throughputMbps);
                      return (
                        <li
                          key={row.key}
                          className="k3__lane"
                          data-k3-lane={row.key}
                          data-k3-tone={tone}
                          title={`${displayName} · ${laneLabel}${row.iface ? ` (${row.iface})` : ''} · ${healthLabel} · ${rateLabel}`}
                        >
                          <span className={`k3__lane-label mono k3__lane-label--${tone}`}>
                            {laneLabel}
                          </span>
                          <svg
                            className="k3__trace"
                            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
                            preserveAspectRatio="none"
                            aria-hidden="true"
                            focusable="false"
                          >
                            <line
                              x1="0"
                              x2={VIEW_W}
                              y1={LANE_BOTTOM}
                              y2={LANE_BOTTOM}
                              className="k3__baseline"
                              vectorEffect="non-scaling-stroke"
                            />
                            {paths.map((path, index) => (
                              <path
                                key={index}
                                d={path.d}
                                fill="none"
                                stroke={healthColor(path.tone)}
                                strokeWidth={1.45}
                                vectorEffect="non-scaling-stroke"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                              />
                            ))}
                          </svg>
                          <span
                            className={`k3__lane-state mono k3__lane-state--${tone}`}
                            aria-hidden="true"
                            title={healthLabel}
                          >
                            {healthGlyph(tone)}
                          </span>
                          <span className="sr-only">{healthLabel}</span>
                        </li>
                      );
                    })}
                  </ul>
                ) : hasRows ? (
                  <p className="k3__group-empty">{t('ov_band_group_empty')}</p>
                ) : null
              ) : null}

              {inScope && deviceRows.length > DEFAULT_LANES ? (
                <div className="k3__more-row">
                  <button
                    type="button"
                    className={`k3__more${!expanded && hiddenDut + hiddenWan > 0 ? ' k3__more--warn' : ''}`}
                    data-k3-more={device.id}
                    aria-expanded={expanded}
                    onClick={() => toggleExpanded(device.id)}
                  >
                    {expanded
                      ? t('ov_band_collapse')
                      : hiddenDut + hiddenWan > 0
                        ? t('ov_band_more_bad', {
                            count: hidden,
                            dut: hiddenDut,
                            wan: hiddenWan,
                          })
                        : t('ov_band_more', { count: hidden })}
                  </button>
                  {expanded && hidden > 0 ? (
                    <span className="k3__more-static">
                      {t('ov_band_more', { count: hidden })}
                    </span>
                  ) : null}
                </div>
              ) : null}

              <button
                type="button"
                className={`k3__bracket ${inScope ? 'k3__bracket--on' : 'k3__bracket--off'}`}
                data-k3-bracket={device.id}
                data-k3-bracket-on={inScope ? '1' : '0'}
                aria-pressed={inScope}
                title={inScope ? t('ov_band_bracket_on_title') : t('ov_band_bracket_off_title')}
                onClick={() => toggle(device.id)}
              >
                <span className="k3__bracket-name">{deviceLabel(device, device.id)}</span>
                {showHost ? <span className="k3__bracket-host mono">{device.host}</span> : null}
                <span className="k3__bracket-count mono">
                  {t('ov_band_clients', { count })}
                </span>
                <span className="k3__bracket-state mono">
                  {inScope ? t('ov_band_in_scope') : t('ov_band_off_scope')}
                </span>
              </button>
            </div>
          );
        })}
      </div>

      <footer className="k3__foot">{t('ov_band_note')}</footer>
    </section>
  );
}
