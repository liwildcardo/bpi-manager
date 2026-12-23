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

function integerCount(value: unknown): value is number {
  return count(value) && Number.isInteger(value);
}

function verdict(value: unknown): value is MonitorReportResult['verdict'] {
  return value === 'pass' || value === 'fail' || value === 'inconclusive';
}

function readDutVerdict(value: unknown): MonitorReportResult['dut_verdicts'][number] {
  if (!value || typeof value !== 'object') throw new Error();
  const dut = value as Partial<MonitorReportResult['dut_verdicts'][number]>;
  if (
    typeof dut.device_id !== 'string' ||
    dut.device_id.trim() === '' ||
    typeof dut.device_name !== 'string' ||
    !verdict(dut.status) ||
    !integerCount(dut.passed) ||
    !integerCount(dut.failed) ||
    !integerCount(dut.inconclusive)
  ) {
    throw new Error();
  }
  return {
    device_id: dut.device_id,
    device_name: dut.device_name,
    status: dut.status,
    passed: dut.passed,
    failed: dut.failed,
    inconclusive: dut.inconclusive,
  };
}

function readReadout(value: unknown): MonitorReportResult['readouts'][number] {
  if (!value || typeof value !== 'object') throw new Error();
  const readout = value as Partial<MonitorReportResult['readouts'][number]>;
  if (typeof readout.label !== 'string' || typeof readout.value !== 'string') throw new Error();
  return { label: readout.label, value: readout.value };
}

/** Validate the report job result before exposing it to the page. */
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
    typeof value.html_path !== 'string' ||
    value.html_path.trim() === '' ||
    !count(value.mounts) ||
    !count(value.raw_samples) ||
    !count(value.rollup_rows) ||
    !count(value.attempts) ||
    typeof value.report_from !== 'number' ||
    !Number.isFinite(value.report_from) ||
    typeof value.report_to !== 'number' ||
    !Number.isFinite(value.report_to) ||
    !verdict(value.verdict) ||
    !integerCount(value.passed_clients) ||
    !integerCount(value.failed_clients) ||
    !integerCount(value.inconclusive_clients) ||
    !Array.isArray(value.dut_verdicts) ||
    !Array.isArray(value.readouts)
  ) {
    throw new Error(invalidMessage);
  }
  let dut_verdicts: MonitorReportResult['dut_verdicts'];
  let readouts: MonitorReportResult['readouts'];
  try {
    dut_verdicts = value.dut_verdicts.map(readDutVerdict);
    readouts = value.readouts.map(readReadout);
  } catch {
    throw new Error(invalidMessage);
  }
  return {
    path: value.path,
    html_path: value.html_path,
    mounts: value.mounts,
    raw_samples: value.raw_samples,
    rollup_rows: value.rollup_rows,
    attempts: value.attempts,
    report_from: value.report_from,
    report_to: value.report_to,
    verdict: value.verdict,
    passed_clients: value.passed_clients,
    failed_clients: value.failed_clients,
    inconclusive_clients: value.inconclusive_clients,
    dut_verdicts,
    readouts,
  };
}

export function hasReportData(result: MonitorReportResult): boolean {
  return result.mounts + result.raw_samples + result.rollup_rows + result.attempts > 0;
}
