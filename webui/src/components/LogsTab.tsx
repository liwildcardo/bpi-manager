/**
 * Monitoring Report page (internal `logs` key) — scope-aware Markdown reports.
 *
 * The backend snapshots scope, display names and the effective range when it
 * accepts the request. The last successful report stays visible when a later
 * attempt fails, and the live diagnostic tape remains in FleetLogPanel.
 */

import { useEffect, useRef, useState } from 'react';
import { Button, Input, Radio } from 'antd';
import { CheckOutlined, CopyOutlined } from '@ant-design/icons';
import {
  apiMonitorReport,
  type JobInfo,
  type MonitorReportClientType,
  type MonitorReportPayload,
  type MonitorReportResult,
} from '../fleet-api';
import {
  formatDateTime,
  hasReportData,
  initialCustomRange,
  parseLocalInput,
  readMonitorReportResult,
} from '../monitor-report';
import { useFleet } from '../fleet-context';
import { runErrorText } from '../fleet-run';
import { useI18n } from '../i18n';
import type { PageKey } from './NavRail';
import DeviceTag from './DeviceTag';
import { DutVerdictList } from './DutVerdictList';
import Panel from './Panel';

export interface LogsTabProps {
  onNavigate: (page: PageKey) => void;
}

type CopyStatus = 'idle' | 'copied' | 'failed';
type RangeMode = 'lifetime' | 'custom';

interface ReportOutcome {
  payload: MonitorReportPayload;
  result: MonitorReportResult;
  devices: number;
  finishedAt: number;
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

/** Copy-to-clipboard button with inline feedback. */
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
    status === 'copied' ? t('logs_copied') : status === 'failed' ? t('logs_copy_failed') : t('logs_copy');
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

  const [rangeMode, setRangeMode] = useState<RangeMode>('lifetime');
  const [clientType, setClientType] = useState<MonitorReportClientType>('all');
  const [range, setRange] = useState(() => initialCustomRange(Date.now()));
  const [busy, setBusy] = useState(false);
  const [jobState, setJobState] = useState<JobInfo['state'] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<ReportOutcome | null>(null);

  useEffect(() => {
    setError(null);
  }, [rangeMode, clientType, range.from, range.to]);

  const fromEpoch = parseLocalInput(range.from);
  const toEpoch = parseLocalInput(range.to);
  let rangeError: string | null = null;
  if (rangeMode === 'custom') {
    if (fromEpoch === null || toEpoch === null) rangeError = t('logs_range_invalid');
    else if (fromEpoch >= toEpoch) rangeError = t('logs_range_order');
  }

  const hasDevices = fleet.devices.length > 0;
  const emptyScope = scoped.length === 0;
  const rangeModeLabel = (value: RangeMode): string =>
    value === 'lifetime' ? t('logs_range_lifetime') : t('logs_range_custom');
  const clientLabel = (value: MonitorReportClientType): string =>
    value === 'all'
      ? t('logs_client_all')
      : value === 'wired'
        ? t('logs_client_wired')
        : t('logs_client_wireless');
  const verdictLabel = (value: MonitorReportResult['verdict']): string =>
    value === 'pass'
      ? t('logs_verdict_pass')
      : value === 'fail'
        ? t('logs_verdict_fail')
        : t('logs_verdict_inconclusive');

  const applyPreset = (minutes: number) => {
    setRange(initialCustomRange(Date.now(), minutes));
  };

  const onGenerate = async () => {
    if (busy || emptyScope || rangeError !== null) return;
    const payload: MonitorReportPayload = { client_type: clientType };
    if (rangeMode === 'custom') {
      if (fromEpoch === null || toEpoch === null) return;
      payload.from = fromEpoch;
      payload.to = toEpoch;
    }
    const devices = scoped.length;
    setBusy(true);
    setJobState('queued');
    setError(null);
    try {
      const job = await apiMonitorReport(payload, (progress) => setJobState(progress.state));
      const result = readMonitorReportResult(job, t('logs_result_invalid'));
      setOutcome({ payload, result, devices, finishedAt: Date.now() });
    } catch (e: unknown) {
      setError(runErrorText(e));
    } finally {
      setBusy(false);
      setJobState(null);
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
        <Panel title={t('logs_export_title')}>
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
                  {fleet.devices.map((device) => (
                    <button
                      key={device.id}
                      type="button"
                      className="clients__chip"
                      data-add-channel={device.id}
                      onClick={() => toggle(device.id)}
                      title={t('scope_add')}
                    >
                      <DeviceTag deviceId={device.id} />
                      <span className="clients__chip-act">{t('scope_add')}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            <div className="logs__grid">
              <div className="logs__field" data-logs-field="range-mode">
                <span className="logs__label">{t('logs_range_mode_label')}</span>
                <Radio.Group
                  className="logs__seg"
                  value={rangeMode}
                  onChange={(event) => setRangeMode(event.target.value as RangeMode)}
                  disabled={busy}
                  optionType="button"
                  buttonStyle="solid"
                  aria-label={t('logs_range_mode_label')}
                >
                  <Radio.Button value="lifetime">{t('logs_range_lifetime')}</Radio.Button>
                  <Radio.Button value="custom">{t('logs_range_custom')}</Radio.Button>
                </Radio.Group>
              </div>
              <div className="logs__field" data-logs-field="client">
                <span className="logs__label">{t('logs_client_type')}</span>
                <Radio.Group
                  className="logs__seg"
                  value={clientType}
                  onChange={(event) => setClientType(event.target.value as MonitorReportClientType)}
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

            <p className="logs__kind-hint" data-logs-kind-hint={rangeMode}>
              {rangeMode === 'lifetime' ? t('logs_lifetime_hint') : t('logs_custom_hint')}
            </p>

            {rangeMode === 'custom' ? (
              <>
                <div className="logs__grid logs__grid--range" data-logs-field="range">
                  <label className="logs__field logs__field--range">
                    <span className="logs__label">{t('logs_from_label')}</span>
                    <Input
                      className="logs__date"
                      type="datetime-local"
                      step={1}
                      value={range.from}
                      onChange={(event) => setRange((prev) => ({ ...prev, from: event.target.value }))}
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
                      onChange={(event) => setRange((prev) => ({ ...prev, to: event.target.value }))}
                      disabled={busy}
                      status={rangeError ? 'error' : undefined}
                      data-logs-to="1"
                      aria-label={t('logs_to_label')}
                    />
                  </label>
                </div>
                <div className="logs__presets" aria-label={t('logs_presets_label')}>
                  <Button size="small" disabled={busy} onClick={() => applyPreset(30)}>
                    {t('logs_preset_30m')}
                  </Button>
                  <Button size="small" disabled={busy} onClick={() => applyPreset(60)}>
                    {t('logs_preset_1h')}
                  </Button>
                  <Button size="small" disabled={busy} onClick={() => applyPreset(24 * 60)}>
                    {t('logs_preset_24h')}
                  </Button>
                  <Button size="small" disabled={busy} onClick={() => applyPreset(7 * 24 * 60)}>
                    {t('logs_preset_7d')}
                  </Button>
                </div>
              </>
            ) : null}
            <p className="logs__range-hint">
              {rangeMode === 'lifetime' ? t('logs_lifetime_detail') : t('logs_range_hint')}
            </p>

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
                onClick={() => void onGenerate()}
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
                    ? jobState === 'queued'
                      ? t('logs_job_queued')
                      : t('logs_export_wait')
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
              data-logs-result-kind={outcome.payload.from === undefined ? 'lifetime' : 'custom'}
            >
              <div className="logs__result-about" data-logs-result-meta="1">
                {t('logs_result_meta', {
                  mode: rangeModeLabel(outcome.payload.from === undefined ? 'lifetime' : 'custom'),
                  clients: clientLabel(outcome.payload.client_type),
                  devices: outcome.devices,
                  range: `${formatDateTime(outcome.result.report_from)} – ${formatDateTime(
                    outcome.result.report_to
                  )}`,
                })}
              </div>
              <p className="logs__verdict" data-logs-verdict={outcome.result.verdict}>
                <span>{t('logs_result_verdict')}</span>
                <strong>{verdictLabel(outcome.result.verdict)}</strong>
              </p>
              <DutVerdictList
                dutVerdicts={outcome.result.dut_verdicts}
                verdictLabel={verdictLabel}
                labels={{
                  passed: t('logs_result_passed'),
                  failed: t('logs_result_failed'),
                  inconclusive: t('logs_result_inconclusive'),
                }}
              />
              <div className="logs__stats">
                <div className="logs__stat">
                  <span className="logs__stat-label">{t('logs_result_passed')}</span>
                  <span
                    className="logs__stat-value mono"
                    data-logs-passed={outcome.result.passed_clients}
                  >
                    {outcome.result.passed_clients}
                  </span>
                </div>
                <div className="logs__stat">
                  <span className="logs__stat-label">{t('logs_result_failed')}</span>
                  <span
                    className="logs__stat-value mono"
                    data-logs-failed={outcome.result.failed_clients}
                  >
                    {outcome.result.failed_clients}
                  </span>
                </div>
                <div className="logs__stat">
                  <span className="logs__stat-label">{t('logs_result_inconclusive')}</span>
                  <span
                    className="logs__stat-value mono"
                    data-logs-inconclusive={outcome.result.inconclusive_clients}
                  >
                    {outcome.result.inconclusive_clients}
                  </span>
                </div>
                <div className="logs__stat">
                  <span className="logs__stat-label">{t('logs_result_mounts')}</span>
                  <span className="logs__stat-value mono" data-logs-mounts={outcome.result.mounts}>
                    {outcome.result.mounts}
                  </span>
                </div>
              </div>
              {!hasReportData(outcome.result) ? (
                <p className="logs__note" data-logs-no-data="1">
                  {t('logs_result_no_data')}
                </p>
              ) : null}
              <div className="logs__file" data-logs-file="path">
                <span className="logs__file-label">{t('logs_result_file')}</span>
                <code className="logs__path mono" data-logs-path={outcome.result.path}>
                  {outcome.result.path}
                </code>
                <CopyButton text={outcome.result.path} copyKey="path" />
              </div>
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
