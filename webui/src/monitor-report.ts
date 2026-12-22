import type { JobInfo, MonitorReportResult } from './fleet-api';

function pad2(value: number): string {
  return String(value).padStart(2, '0');
}

/** Epoch ms → value for `<input type="datetime-local">` (local time, seconds). */
export function toLocalInput(epochMs: number): string {
  const date = new Date(epochMs);
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(
    date.getHours()
  )}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
}

/** `<input type="datetime-local">` value → epoch seconds, or null when invalid. */
export function parseLocalInput(value: string): number | null {
  if (!value) return null;
  const ms = new Date(value).getTime();
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}

export function formatDateTime(epochSeconds: number): string {
  const date = new Date(epochSeconds * 1000);
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours()
  )}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
}

/** Existing local datetime controls default to a recent, explicit custom range. */
export function initialCustomRange(
  nowMs: number,
  minutes = 30
): { from: string; to: string } {
  return {
    from: toLocalInput(nowMs - minutes * 60 * 1000),
    to: toLocalInput(nowMs),
  };
}

function count(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0;
}

/** Validate the seven-field report job result before exposing it to the page. */
export function readMonitorReportResult(
  job: Pick<JobInfo, 'result'>,
  invalidMessage: string
): MonitorReportResult {
  const raw = job.result;
  if (!raw || typeof raw !== 'object') throw new Error(invalidMessage);
  const value = raw as Partial<MonitorReportResult>;
  if (
    typeof value.path !== 'string' ||
    value.path.trim() === '' ||
    !count(value.mounts) ||
    !count(value.raw_samples) ||
    !count(value.rollup_rows) ||
    !count(value.attempts) ||
    typeof value.report_from !== 'number' ||
    !Number.isFinite(value.report_from) ||
    typeof value.report_to !== 'number' ||
    !Number.isFinite(value.report_to)
  ) {
    throw new Error(invalidMessage);
  }
  return {
    path: value.path,
    mounts: value.mounts,
    raw_samples: value.raw_samples,
    rollup_rows: value.rollup_rows,
    attempts: value.attempts,
    report_from: value.report_from,
    report_to: value.report_to,
  };
}

export function hasReportData(result: MonitorReportResult): boolean {
  return result.mounts + result.raw_samples + result.rollup_rows + result.attempts > 0;
}
