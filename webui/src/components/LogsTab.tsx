/**
 * Logs & Export page (Task 13) — scope-aware CSV export.
 *
 * One export covers the whole current scope (the backend snapshots the scope
 * when the request is accepted) and one time range:
 *   - 采样明细（含客户端汇总） → `kind:'samples'`: a detail CSV plus a sibling
 *     client-summary CSV (`summary_path`); optional wired/wireless filter;
 *   - 事件流水 → `kind:'events'`: one log-event CSV (`summary_path: null`);
 *     the client filter is ignored by the backend (still sent, per contract).
 *
 * `apiFleetExport` starts the job and resolves with the finished `JobInfo`;
 * the finished files live in `job.result = {path, rows, summary_path}`. The
 * last successful outcome stays on screen (and survives a failed re-run) with
 * copy buttons for both paths; the live log tape stays in `FleetLogPanel`.
 */

import { useEffect, useRef, useState } from 'react';
import { Button, Input, Radio } from 'antd';
import { CheckOutlined, CopyOutlined } from '@ant-design/icons';
import {
  apiFleetExport,
  type FleetExportClientType,
  type FleetExportKind,
  type FleetExportPayload,
  type FleetExportResult,
  type JobInfo,
} from '../fleet-api';
import { useFleet } from '../fleet-context';
import { runErrorText } from '../fleet-run';
import { useI18n } from '../i18n';
import type { PageKey } from './NavRail';
import DeviceTag from './DeviceTag';
import Panel from './Panel';

export interface LogsTabProps {
  onNavigate: (page: PageKey) => void;
}

type CopyStatus = 'idle' | 'copied' | 'failed';

interface ExportOutcome {
  payload: FleetExportPayload;
  result: FleetExportResult;
  /** Devices in scope when the export request was accepted. */
  devices: number;
  /** Local epoch milliseconds when the job settled. */
  finishedAt: number;
}

const RANGE_MINUTES = 30;

function pad2(value: number): string {
  return String(value).padStart(2, '0');
}

/** Epoch ms → value for `<input type="datetime-local">` (local time, seconds precision). */
function toLocalInput(epochMs: number): string {
  const d = new Date(epochMs);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(
    d.getHours()
  )}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}

/** `<input type="datetime-local">` value → epoch seconds, or null when invalid. */
function parseLocalInput(value: string): number | null {
  if (!value) return null;
  const ms = new Date(value).getTime();
  if (!Number.isFinite(ms)) return null;
  return Math.floor(ms / 1000);
}

/** Epoch seconds → `YYYY-MM-DD HH:mm:ss` in local time. */
function formatDateTime(epochSeconds: number): string {
  const d = new Date(epochSeconds * 1000);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(
    d.getHours()
  )}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}

/** Default range: the last 30 minutes, in local time. */
function initialRange(): { from: string; to: string } {
  const now = Date.now();
  return { from: toLocalInput(now - RANGE_MINUTES * 60 * 1000), to: toLocalInput(now) };
}

/** Read `job.result` (`{path, rows, summary_path}`) or fail with a readable message. */
function readExportResult(job: JobInfo, invalidMessage: string): FleetExportResult {
  const raw = job.result;
  if (!raw || typeof raw !== 'object') throw new Error(invalidMessage);
  const value = raw as Partial<FleetExportResult>;
  if (typeof value.path !== 'string' || value.path.trim() === '') {
    throw new Error(invalidMessage);
  }
  const rows = typeof value.rows === 'number' && Number.isFinite(value.rows) ? value.rows : 0;
  const summary =
    typeof value.summary_path === 'string' && value.summary_path.trim() !== ''
      ? value.summary_path
      : null;
  return { path: value.path, rows, summary_path: summary };
}

/** Clipboard write with an execCommand fallback for non-secure origins. */
async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to the legacy path */
  }
  try {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.top = '-1000px';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const ok = typeof document.execCommand === 'function' ? document.execCommand('copy') : false;
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

/** Copy-to-clipboard button with inline "Copied" / "Copy failed" feedback. */
function CopyButton({ text, copyKey }: { text: string; copyKey: string }): JSX.Element {
  const { t } = useI18n();
  const [status, setStatus] = useState<CopyStatus>('idle');
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timerRef.current !== null) clearTimeout(timerRef.current);
    },
    []
  );

  const onCopy = async () => {
    const ok = await copyToClipboard(text);
    setStatus(ok ? 'copied' : 'failed');
    if (timerRef.current !== null) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      setStatus('idle');
    }, 2000);
  };

  const label =
    status === 'copied'
      ? t('logs_copied')
      : status === 'failed'
        ? t('logs_copy_failed')
        : t('logs_copy');
  const className =
    status === 'copied'
      ? 'logs__copy logs__copy--ok'
      : status === 'failed'
        ? 'logs__copy logs__copy--bad'
        : 'logs__copy';

  return (
    <Button
      size="small"
      className={className}
      icon={status === 'copied' ? <CheckOutlined /> : <CopyOutlined />}
      onClick={() => void onCopy()}
      data-log-copy={copyKey}
      data-copied={status === 'copied' ? '1' : '0'}
      aria-live="polite"
    >
      {label}
    </Button>
  );
}

export default function LogsTab({ onNavigate }: LogsTabProps): JSX.Element {
  const { t } = useI18n();
  const { fleet, scoped, toggle, loading, error: loadError, refresh } = useFleet();

  const [kind, setKind] = useState<FleetExportKind>('samples');
  const [clientType, setClientType] = useState<FleetExportClientType>('all');
  const [range, setRange] = useState<{ from: string; to: string }>(initialRange);
  // True once the user edited either end of the range. While untouched the
  // default stays "the last 30 minutes": it is refreshed on a timer and again
  // right before export, so a stale mount-time `to` is never sent.
  const [rangeTouched, setRangeTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<ExportOutcome | null>(null);

  // Any form edit invalidates the previous export error (it described the old
  // inputs).
  useEffect(() => {
    setError(null);
  }, [kind, clientType, range.from, range.to]);

  // Keep the untouched default range honest while the page stays open.
  useEffect(() => {
    if (rangeTouched) return undefined;
    const timer = setInterval(() => setRange(initialRange()), 30_000);
    return () => clearInterval(timer);
  }, [rangeTouched]);

  const fromEpoch = parseLocalInput(range.from);
  const toEpoch = parseLocalInput(range.to);
  let rangeError: string | null = null;
  if (fromEpoch === null || toEpoch === null) rangeError = t('logs_range_invalid');
  else if (fromEpoch > toEpoch) rangeError = t('logs_range_order');

  const hasDevices = fleet.devices.length > 0;
  const emptyScope = scoped.length === 0;

  const kindLabel = (value: FleetExportKind): string =>
    value === 'samples' ? t('logs_kind_samples') : t('logs_kind_events');
  const clientLabel = (value: FleetExportClientType): string =>
    value === 'all'
      ? t('logs_client_all')
      : value === 'wired'
        ? t('logs_client_wired')
        : t('logs_client_wireless');

  const onExport = async () => {
    if (busy || emptyScope || rangeError !== null || fromEpoch === null || toEpoch === null) {
      return;
    }
    // The user never touched the range: export the last 30 minutes as of now
    // (not as of when the page mounted) and show that range in the inputs.
    let exportFrom = fromEpoch;
    let exportTo = toEpoch;
    if (!rangeTouched) {
      const fresh = initialRange();
      const freshFrom = parseLocalInput(fresh.from);
      const freshTo = parseLocalInput(fresh.to);
      if (freshFrom === null || freshTo === null) return;
      setRange(fresh);
      exportFrom = freshFrom;
      exportTo = freshTo;
    }
    const payload: FleetExportPayload = {
      kind,
      from: exportFrom,
      to: exportTo,
      // Event exports ignore the filter, but the payload always carries it.
      client_type: clientType,
    };
    // The backend snapshots the scope when it accepts the request, so record
    // the count now rather than reading a possibly changed scope afterwards.
    const devices = scoped.length;
    setBusy(true);
    setError(null);
    try {
      const job = await apiFleetExport(payload);
      const result = readExportResult(job, t('logs_result_invalid'));
      setOutcome({ payload, result, devices, finishedAt: Date.now() });
    } catch (e: unknown) {
      // Keep the last successful outcome on screen; show the failure near the form.
      setError(runErrorText(e));
    } finally {
      setBusy(false);
    }
  };

  let content: JSX.Element;
  if (loading && !hasDevices) {
    content = (
      <div className="page-empty page-empty--loading" role="status" aria-live="polite">
        <p className="page-empty__text">{t('shell_loading')}</p>
      </div>
    );
  } else if (loadError && !hasDevices) {
    content = (
      <div className="page-empty page-empty--error" role="alert">
        <p className="page-empty__text">{t('shell_load_failed', { error: loadError })}</p>
        <button type="button" className="btn-amber" onClick={() => void refresh()}>
          {t('refresh')}
        </button>
      </div>
    );
  } else if (!hasDevices) {
    content = (
      <div className="page-empty" data-logs-empty="1">
        <p className="page-empty__text">{t('empty_no_devices')}</p>
        <button type="button" className="btn-amber" onClick={() => onNavigate('devices')}>
          {t('empty_go_devices')}
        </button>
      </div>
    );
  } else {
    content = (
      <>
        <Panel
          title={t('logs_export_title')}
          meta={
            <span className="mono" data-logs-scope-meta={scoped.length}>
              {t('scope_devices_meta', { devices: scoped.length })}
            </span>
          }
        >
          <div className="logs__form" data-logs-form="1">
            <p
              className={
                emptyScope ? 'logs__scope-hint logs__scope-hint--empty' : 'logs__scope-hint'
              }
              data-logs-scope-hint={emptyScope ? 'empty' : 'ok'}
            >
              {t('logs_scope_hint', { devices: scoped.length })}
            </p>

            {emptyScope ? (
              <div className="logs__scope-empty" data-logs-scope-empty="1">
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
            ) : null}

            <div className="logs__grid">
              <div className="logs__field" data-logs-field="kind">
                <span className="logs__label">{t('logs_kind_label')}</span>
                <Radio.Group
                  className="logs__seg"
                  value={kind}
                  onChange={(event) => setKind(event.target.value as FleetExportKind)}
                  disabled={busy}
                  optionType="button"
                  buttonStyle="solid"
                  aria-label={t('logs_kind_label')}
                >
                  <Radio.Button value="samples">{t('logs_kind_samples')}</Radio.Button>
                  <Radio.Button value="events">{t('logs_kind_events')}</Radio.Button>
                </Radio.Group>
              </div>
              <div className="logs__field" data-logs-field="client">
                <span className="logs__label">{t('logs_client_type')}</span>
                <Radio.Group
                  className="logs__seg"
                  value={clientType}
                  onChange={(event) =>
                    setClientType(event.target.value as FleetExportClientType)
                  }
                  disabled={busy}
                  optionType="button"
                  buttonStyle="solid"
                  aria-label={t('logs_client_type')}
                >
                  <Radio.Button value="all">{t('logs_client_all')}</Radio.Button>
                  <Radio.Button value="wired">{t('logs_client_wired')}</Radio.Button>
                  <Radio.Button value="wireless">{t('logs_client_wireless')}</Radio.Button>
                </Radio.Group>
              </div>
            </div>

            <p className="logs__kind-hint" data-logs-kind-hint={kind}>
              {kind === 'samples'
                ? t('logs_kind_samples_hint')
                : `${t('logs_kind_events_hint')} ${t('logs_events_client_hint')}`}
            </p>

            <div className="logs__grid logs__grid--range" data-logs-field="range">
              <label className="logs__field logs__field--range">
                <span className="logs__label">{t('logs_from_label')}</span>
                <Input
                  className="logs__date"
                  type="datetime-local"
                  step={1}
                  value={range.from}
                  onChange={(event) => {
                    setRangeTouched(true);
                    setRange((prev) => ({ ...prev, from: event.target.value }));
                  }}
                  disabled={busy}
                  status={rangeError ? 'error' : undefined}
                  data-logs-from="1"
                  aria-label={t('logs_from_label')}
                />
              </label>
              <label className="logs__field logs__field--range">
                <span className="logs__label">{t('logs_to_label')}</span>
                <Input
                  className="logs__date"
                  type="datetime-local"
                  step={1}
                  value={range.to}
                  onChange={(event) => {
                    setRangeTouched(true);
                    setRange((prev) => ({ ...prev, to: event.target.value }));
                  }}
                  disabled={busy}
                  status={rangeError ? 'error' : undefined}
                  data-logs-to="1"
                  aria-label={t('logs_to_label')}
                />
              </label>
            </div>
            <p className="logs__range-hint">{t('logs_range_hint')}</p>

            {error ? (
              <div className="logs__error" role="alert" data-logs-error="1">
                {t('logs_export_failed', { error })}
              </div>
            ) : null}

            <div className="logs__actions">
              <Button
                type="primary"
                loading={busy}
                disabled={busy || emptyScope || rangeError !== null}
                onClick={() => void onExport()}
                data-action="logs-export"
                data-logs-submit="1"
              >
                {busy ? t('logs_exporting') : t('logs_export_btn')}
              </Button>
              <span
                className={
                  rangeError || (emptyScope && !busy)
                    ? 'logs__hint logs__hint--warn'
                    : 'logs__hint'
                }
                data-logs-hint="1"
              >
                {rangeError
                  ? rangeError
                  : busy
                    ? t('logs_export_wait')
                    : emptyScope
                      ? t('logs_scope_empty_hint')
                      : t('logs_action_hint')}
              </span>
            </div>
          </div>
        </Panel>

        <Panel
          title={t('logs_result_title')}
          meta={
            outcome ? (
              <span className="mono" data-logs-result-at={outcome.finishedAt}>
                {t('logs_result_at', {
                  time: formatDateTime(Math.floor(outcome.finishedAt / 1000)),
                })}
              </span>
            ) : undefined
          }
        >
          {outcome ? (
            <div
              className="logs__result"
              data-logs-result="1"
              data-logs-result-kind={outcome.payload.kind}
            >
              <div className="logs__result-about" data-logs-result-meta="1">
                {outcome.payload.kind === 'samples'
                  ? t('logs_result_meta', {
                      kind: kindLabel(outcome.payload.kind),
                      clients: clientLabel(outcome.payload.client_type),
                      devices: outcome.devices,
                      range: `${formatDateTime(outcome.payload.from)} – ${formatDateTime(
                        outcome.payload.to
                      )}`,
                    })
                  : t('logs_result_meta_events', {
                      kind: kindLabel(outcome.payload.kind),
                      devices: outcome.devices,
                      range: `${formatDateTime(outcome.payload.from)} – ${formatDateTime(
                        outcome.payload.to
                      )}`,
                    })}
              </div>
              <div className="logs__stats">
                <div className="logs__stat">
                  <span className="logs__stat-label">{t('logs_result_rows')}</span>
                  <span
                    className="logs__stat-value mono"
                    data-logs-rows={outcome.result.rows}
                  >
                    {outcome.result.rows}
                  </span>
                </div>
              </div>
              <div className="logs__file" data-logs-file="path">
                <span className="logs__file-label">{t('logs_result_file')}</span>
                <code className="logs__path mono" data-logs-path={outcome.result.path}>
                  {outcome.result.path}
                </code>
                <CopyButton text={outcome.result.path} copyKey="path" />
              </div>
              {outcome.result.summary_path ? (
                <div className="logs__file" data-logs-file="summary">
                  <span className="logs__file-label">{t('logs_result_summary')}</span>
                  <code
                    className="logs__path mono"
                    data-logs-path={outcome.result.summary_path}
                  >
                    {outcome.result.summary_path}
                  </code>
                  <CopyButton text={outcome.result.summary_path} copyKey="summary" />
                </div>
              ) : outcome.payload.kind === 'events' ? (
                <p className="logs__note" data-logs-no-summary="1">
                  {t('logs_result_no_summary')}
                </p>
              ) : null}
              <p className="logs__note">{t('logs_result_saved_hint')}</p>
            </div>
          ) : (
            <p className="logs__result-empty" data-logs-result-empty="1">
              {t('logs_result_empty')}
            </p>
          )}
        </Panel>
      </>
    );
  }

  return (
    <div className="page page--logs" data-page="logs">
      <header className="page-head">
        <h1 className="page-head__title">{t('nav_logs')}</h1>
        <span className="page-head__rule" aria-hidden="true" />
        {hasDevices ? (
          <span className="page-head__count" data-logs-scope-count={scoped.length}>
            {t('scope_devices_meta', { devices: scoped.length })}
          </span>
        ) : null}
      </header>
      {content}
    </div>
  );
}
