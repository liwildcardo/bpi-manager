/**
 * Top bar: brand, the scope-level actions (fleet simulation start/stop, log
 * export), the aggregate simulation progress readout, the online counter and
 * the clock.
 *
 * Task 11 wires the three actions:
 *   - 全群仿真: with a persisted `lastSimConfig` it directly starts
 *     `apiFleetSimStart(lastSimConfig)` on the current scope; without one it
 *     opens the simulation page to configure a run first;
 *   - 停止: `apiFleetSimStop(lastSimConfig.client_type)` (enabled once a last
 *     successful config exists);
 *   - 导出日志: opens the logs page (Task 13 fills the page body).
 *
 * The aggregate readout follows `fleet_sim_start` / `fleet_sim_stop` SSE `job`
 * events, so it shows the same `ok/total done · failed failed` summary whether
 * the run was started here or on the simulation page:
 * `per_device[id].state === 'done'` counts as done, `'error'` as failed.
 */

import { useEffect, useRef, useState } from 'react';
import { App as AntdApp } from 'antd';
import { on } from '../events';
import {
  apiFleetSimStart,
  apiFleetSimStop,
  apiGetJob,
  type FanoutDeviceResult,
  type FanoutResult,
  type FleetSimDeviceResult,
  type JobInfo,
} from '../fleet-api';
import { useFleet } from '../fleet-context';
import { runErrorText } from '../fleet-run';
import { useI18n } from '../i18n';
import type { PageKey } from './NavRail';

interface TopBarProps {
  onNavigate: (page: PageKey) => void;
}

interface SimAggregate {
  /** Devices whose start call succeeded (`state === 'done'`). */
  ok: number;
  total: number;
  failed: number;
}

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function formatClock(date: Date): string {
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

/** Read `{done, total, per_device}` from a finished fan-out job result. */
function aggregateFromResult(result: unknown): SimAggregate | null {
  if (!result || typeof result !== 'object') return null;
  const fanout = result as Partial<FanoutResult<unknown>>;
  const perDevice = fanout.per_device;
  if (!perDevice || typeof perDevice !== 'object') return null;
  const entries = Object.values(perDevice) as Array<{ state?: string } | null | undefined>;
  let ok = 0;
  let failed = 0;
  for (const entry of entries) {
    if (!entry) continue;
    if (entry.state === 'done') ok += 1;
    else if (entry.state === 'error') failed += 1;
  }
  const total =
    typeof fanout.total === 'number' && Number.isFinite(fanout.total)
      ? fanout.total
      : entries.length;
  return { ok, total, failed };
}

/** Per-device entries of a finished fleet start job (null when malformed). */
function perDeviceFromResult(
  result: unknown
): Record<string, FanoutDeviceResult<FleetSimDeviceResult>> | null {
  if (!result || typeof result !== 'object') return null;
  const perDevice = (result as Partial<FanoutResult<FleetSimDeviceResult>>).per_device;
  if (!perDevice || typeof perDevice !== 'object') return null;
  return perDevice;
}

/**
 * Count devices on which at least one client actually started/queued (the
 * per-device fan-out entry can be `done` with zero eligible clients), plus
 * the skipped-client total for the toast.
 */
function startedDevicesFrom(
  perDevice: Record<string, FanoutDeviceResult<FleetSimDeviceResult>> | null
): { devices: number; skipped: number } | null {
  if (!perDevice) return null;
  let devices = 0;
  let skipped = 0;
  for (const entry of Object.values(perDevice)) {
    if (!entry || entry.state !== 'done' || !entry.result) continue;
    const started = Number.isFinite(entry.result.started) ? entry.result.started : 0;
    const queued = Number.isFinite(entry.result.queued) ? entry.result.queued : 0;
    if (started + queued > 0) devices += 1;
    skipped += Number.isFinite(entry.result.skipped) ? (entry.result.skipped ?? 0) : 0;
  }
  return { devices, skipped };
}

export default function TopBar({ onNavigate }: TopBarProps): JSX.Element {
  const { t } = useI18n();
  const { message } = AntdApp.useApp();
  const { fleet, lastSimConfig, setSimOutcomes } = useFleet();
  const [now, setNow] = useState(() => new Date());
  const [agg, setAgg] = useState<SimAggregate | null>(null);
  const [localBusy, setLocalBusy] = useState<'start' | 'stop' | null>(null);
  // Fleet simulation jobs started on the simulation page also disable the top
  // bar buttons and show their "in flight" label.
  const [remoteBusy, setRemoteBusy] = useState<'start' | 'stop' | null>(null);
  const remoteTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Id of the in-flight fleet sim job whose liveness the safety timer checks.
  const remoteJobRef = useRef<string | null>(null);
  const busy = localBusy ?? remoteBusy;

  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);

  // Aggregate progress from every fleet-simulation job (top bar or page).
  // The 120 s timeout is a safety net for a missed terminal SSE frame, but it
  // must never blindly re-enable Start/Stop while a slow fan-out is still
  // running: it reconciles through GET /api/jobs/{id} instead and only clears
  // the busy state (and applies the summary) once the job is really terminal.
  useEffect(() => {
    let disposed = false;
    const clearRemoteTimer = () => {
      if (remoteTimerRef.current !== null) {
        clearTimeout(remoteTimerRef.current);
        remoteTimerRef.current = null;
      }
    };
    const applyTerminal = (
      action: 'start' | 'stop',
      state: JobInfo['state'],
      result: unknown
    ) => {
      setRemoteBusy(null);
      if (action === 'start') {
        // A new run supersedes the previous run's summary.
        setAgg(state === 'done' ? aggregateFromResult(result) : null);
      } else if (action === 'stop' && state === 'done') {
        // A stop supersedes the last start summary; nothing is "done" anymore.
        setAgg(null);
      }
    };
    const reconcile = async (jobId: string, action: 'start' | 'stop'): Promise<void> => {
      if (disposed || remoteJobRef.current !== jobId) return;
      try {
        const job = await apiGetJob(jobId);
        if (disposed || remoteJobRef.current !== jobId) return;
        if (job.state === 'queued' || job.state === 'running') {
          // Slow fan-out still running: keep the buttons disabled and re-check.
          setRemoteBusy(action);
          scheduleReconcile(jobId, action);
          return;
        }
        remoteJobRef.current = null;
        clearRemoteTimer();
        applyTerminal(action, job.state, job.result);
      } catch {
        // The reconciliation request failed (transient): keep the busy state
        // rather than re-enabling Start/Stop on a possibly running fan-out,
        // and retry sooner than the full 120 s safety interval.
        if (!disposed && remoteJobRef.current === jobId) {
          scheduleReconcile(jobId, action, 15_000);
        }
      }
    };
    const scheduleReconcile = (
      jobId: string,
      action: 'start' | 'stop',
      delay = 120_000
    ) => {
      clearRemoteTimer();
      remoteTimerRef.current = setTimeout(() => {
        void reconcile(jobId, action);
      }, delay);
    };
    const off = on('job', (event) => {
      if (event.kind !== 'fleet_sim_start' && event.kind !== 'fleet_sim_stop') return;
      const action = event.kind === 'fleet_sim_start' ? 'start' : 'stop';
      if (event.state === 'queued' || event.state === 'running') {
        remoteJobRef.current = event.job_id;
        setRemoteBusy(action);
        scheduleReconcile(event.job_id, action);
        return;
      }
      // Ignore a stale terminal frame from an older job while a newer one is
      // the tracked in-flight job.
      if (remoteJobRef.current !== null && remoteJobRef.current !== event.job_id) return;
      remoteJobRef.current = null;
      clearRemoteTimer();
      applyTerminal(action, event.state, event.result);
    });
    return () => {
      disposed = true;
      off();
      clearRemoteTimer();
    };
  }, []);

  const total = fleet.devices.length;
  const online = fleet.devices.filter((d) => d.online || d.connected).length;

  const lastTypeLabel = lastSimConfig
    ? lastSimConfig.client_type === 'wired'
      ? t('sim_client_type_wired')
      : t('sim_client_type_wireless')
    : '';

  const startTitle = lastSimConfig
    ? t('top_start_last_hint', { type: lastTypeLabel })
    : t('top_go_simulation');
  const stopTitle = lastSimConfig
    ? t('top_stop_last_hint', { type: lastTypeLabel })
    : t('top_stop_hint');

  const handleStart = async () => {
    if (busy) return;
    if (!lastSimConfig) {
      onNavigate('simulation');
      return;
    }
    const cfg = lastSimConfig;
    setLocalBusy('start');
    setAgg(null);
    try {
      const job = await apiFleetSimStart(cfg);
      // Share the per-device start timestamps with the simulation page, so a
      // run started from the top bar still fills its progress table.
      const perDevice = perDeviceFromResult(job.result);
      if (perDevice) setSimOutcomes(cfg.client_type, perDevice);
      const next = aggregateFromResult(job.result);
      setAgg(next);
      const startedInfo = startedDevicesFrom(perDevice);
      if (!next || next.total === 0) {
        message.warning(t('top_sim_no_scope'));
      } else if (next.failed > 0) {
        message.warning(
          t('top_sim_start_done', { ok: next.ok, total: next.total, failed: next.failed }),
          6
        );
      } else if (startedInfo && startedInfo.devices === 0) {
        // Fan-out succeeded but no client was eligible on any device.
        message.warning(t('sim_nothing_started', { skipped: startedInfo.skipped }));
      } else if (startedInfo && startedInfo.skipped > 0) {
        message.success(
          t('sim_started_ok_skipped', {
            devices: startedInfo.devices,
            skipped: startedInfo.skipped,
          })
        );
      } else {
        message.success(t('top_sim_start_done_ok', { ok: next.ok }));
      }
    } catch (e) {
      setAgg(null);
      message.error(t('top_sim_start_failed', { error: runErrorText(e) }), 6);
    } finally {
      setLocalBusy(null);
      setRemoteBusy(null);
    }
  };

  const handleStop = async () => {
    if (busy || !lastSimConfig) return;
    const type = lastSimConfig.client_type;
    setLocalBusy('stop');
    try {
      await apiFleetSimStop(type);
      setAgg(null);
      message.success(t('top_sim_stopped_ok'));
    } catch (e) {
      message.error(t('top_sim_stop_failed', { error: runErrorText(e) }), 6);
    } finally {
      setLocalBusy(null);
      setRemoteBusy(null);
    }
  };

  let aggText = '';
  let aggClass = 'topbar__agg';
  if (busy === 'start') {
    aggText = t('top_sim_starting');
    aggClass += ' topbar__agg--live';
  } else if (busy === 'stop') {
    aggText = t('top_sim_stopping');
    aggClass += ' topbar__agg--live';
  } else if (agg && agg.total > 0) {
    aggText =
      agg.failed > 0
        ? t('top_sim_agg', { ok: agg.ok, total: agg.total, failed: agg.failed })
        : t('top_sim_agg_ok', { ok: agg.ok, total: agg.total });
    if (agg.failed > 0) aggClass += ' topbar__agg--bad';
  }
  const aggData =
    agg && !busy ? `${agg.ok}/${agg.total}/${agg.failed}` : undefined;

  return (
    <header className="topbar">
      <div className="topbar__brand">
        <span className="topbar__mark" aria-hidden="true" />
        <span className="topbar__brand-text">
          BPI <span className="topbar__brand-dot" aria-hidden="true">·</span> FLEET
        </span>
      </div>

      <div
        className="topbar__actions"
        role="group"
        aria-label={t('top_actions_label')}
        data-sim-busy={busy ?? undefined}
      >
        <button
          type="button"
          className="topbar__btn topbar__btn--primary"
          data-action="fleet-sim-start"
          disabled={busy !== null}
          aria-busy={busy === 'start' || undefined}
          onClick={() => void handleStart()}
          title={startTitle}
        >
          {t('top_sim_start')}
        </button>
        <button
          type="button"
          className="topbar__btn"
          data-action="fleet-sim-stop"
          disabled={busy !== null || !lastSimConfig}
          aria-busy={busy === 'stop' || undefined}
          onClick={() => void handleStop()}
          title={stopTitle}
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
        {aggText ? (
          <span
            className={aggClass}
            role="status"
            aria-live="polite"
            aria-label={t('top_sim_agg_label')}
            data-sim-aggregate={aggData}
            title={aggText}
          >
            {aggText}
          </span>
        ) : null}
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
