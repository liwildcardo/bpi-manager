/**
 * Pure monitor-data helpers shared by the Monitor page and the overview K3
 * trace band (Task 12).
 *
 * The backend samples every in-scope client on one round timestamp `ts`
 * (monitor.MonitorSampler.sample_once), so all devices/clients of a round share
 * the same `x`. That makes per-`ts` aggregation exact — no cross-device bucket
 * drift — and the 30-minute window is simply the last 1800 s of samples.
 *
 * Health definition (design spec §5.6): a client is healthy when BOTH its
 * client→DUT link and its client→WAN link have no failure (`loss < 1`) in the
 * latest reading inside the window. Each client with a known result counts once;
 * DUT-only failures are amber, WAN failures red (a client with both links down
 * is red / WAN-broken, never counted twice as two "unhealthy clients").
 */

import type { MonitorSample } from './fleet-api';
import { finiteOrNull, type ChartPoint } from './components/charts/chart-utils';

export const MONITOR_WINDOW_S = 1800;
export const MONITOR_BUCKET_S = 5;
/**
 * Per-client row cap: 30 min at the default 5 s interval is 360 rows, so this
 * never trims design-point data while bounding memory when sampling is set to
 * 1–2 s (where 30 min would otherwise be 900–1800 rows per client).
 */
export const MONITOR_MAX_ROWS_PER_CLIENT = 720;
/** Aggregate / detail charts bucket-average beyond this many points. */
export const MONITOR_CHART_MAX_POINTS = 360;

export type MonitorClientType = MonitorSample['client_type'];
export type LinkState = 'ok' | 'fail' | 'unknown';
/** Per-client health tone: ok = both links up, dut = DUT-only issue, wan = WAN down (incl. both), unknown. */
export type HealthTone = 'ok' | 'dut' | 'wan' | 'unknown';

const SCOPE_JOIN = '\u0001';
const TYPE_ORDER: Record<string, number> = { wireless: 0, wired: 1 };
const TONE_SEVERITY: Record<HealthTone, number> = { ok: 0, unknown: 1, dut: 2, wan: 3 };

// ────────────────────────────── errors ──

export function monitorErrorText(error: unknown): string {
  if (error instanceof Error) return error.message || error.name;
  return String(error);
}

// ────────────────────────────── normalization ──

function text(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value === null || value === undefined) return '';
  return String(value);
}

function numberOrNull(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function boolOrNull(value: unknown): boolean | null {
  if (typeof value === 'boolean') return value;
  if (value === 1 || value === '1' || value === 'true') return true;
  if (value === 0 || value === '0' || value === 'false') return false;
  return null;
}

function intOrZero(value: unknown): number {
  const parsed = numberOrNull(value);
  return parsed === null ? 0 : Math.trunc(parsed);
}

/**
 * Coerce one raw sample row (GET /api/monitor/samples or an SSE `monitor` batch)
 * into the typed `MonitorSample`. Rows without `ts` or a device id are dropped.
 */
export function normalizeMonitorSample(
  raw: Record<string, unknown>,
  fallbackDeviceId?: string
): MonitorSample | null {
  const ts = numberOrNull(raw.ts);
  const deviceId = text(raw.device_id) || (fallbackDeviceId ?? '');
  if (ts === null || !deviceId) return null;
  const deviceHost = text(raw.device_host);
  const deviceName = text(raw.device_name);
  return {
    ts,
    device_id: deviceId,
    client_type: raw.client_type === 'wired' ? 'wired' : 'wireless',
    index: intOrZero(raw.index),
    iface: text(raw.iface),
    mac: text(raw.mac),
    state: text(raw.state),
    tx_rate: numberOrNull(raw.tx_rate),
    rx_rate: numberOrNull(raw.rx_rate),
    rssi: numberOrNull(raw.rssi),
    ip: text(raw.ip),
    ping_dut_rtt: numberOrNull(raw.ping_dut_rtt),
    ping_dut_loss: numberOrNull(raw.ping_dut_loss),
    ping_wan_rtt: numberOrNull(raw.ping_wan_rtt),
    ping_wan_loss: numberOrNull(raw.ping_wan_loss),
    dns_ok: boolOrNull(raw.dns_ok),
    dns_ms: numberOrNull(raw.dns_ms),
    http_code: numberOrNull(raw.http_code),
    http_ms: numberOrNull(raw.http_ms),
    rx_bps: numberOrNull(raw.rx_bps),
    tx_bps: numberOrNull(raw.tx_bps),
    rx_bytes: numberOrNull(raw.rx_bytes),
    tx_bytes: numberOrNull(raw.tx_bytes),
    ...(deviceHost ? { device_host: deviceHost } : {}),
    ...(deviceName ? { device_name: deviceName } : {}),
  };
}

export function normalizeMonitorRows(
  rows: readonly Record<string, unknown>[],
  fallbackDeviceId?: string
): MonitorSample[] {
  const out: MonitorSample[] = [];
  for (const raw of rows) {
    if (!raw || typeof raw !== 'object') continue;
    const sample = normalizeMonitorSample(raw, fallbackDeviceId);
    if (sample) out.push(sample);
  }
  return out;
}

// ────────────────────────────── identity ──

export function monitorClientKey(
  sample: Pick<MonitorSample, 'device_id' | 'client_type' | 'index'>
): string {
  return `${sample.device_id}${SCOPE_JOIN}${sample.client_type}${SCOPE_JOIN}${sample.index}`;
}

export function monitorSampleKey(
  sample: Pick<MonitorSample, 'device_id' | 'client_type' | 'index' | 'ts'>
): string {
  return `${monitorClientKey(sample)}${SCOPE_JOIN}${Math.round(sample.ts * 1000)}`;
}

/** Short client label used in lanes: `W0` (wireless #0) / `E0` (wired #0). */
export function monitorClientLabel(
  sample: Pick<MonitorSample, 'client_type' | 'index'>
): string {
  return `${sample.client_type === 'wireless' ? 'W' : 'E'}${sample.index}`;
}

// ────────────────────────────── window / merge ──

export function sortMonitorSamples(rows: readonly MonitorSample[]): MonitorSample[] {
  return [...rows].sort((a, b) => {
    if (a.ts !== b.ts) return a.ts - b.ts;
    if (a.device_id !== b.device_id) return a.device_id < b.device_id ? -1 : 1;
    const typeDelta = (TYPE_ORDER[a.client_type] ?? 2) - (TYPE_ORDER[b.client_type] ?? 2);
    if (typeDelta !== 0) return typeDelta;
    return a.index - b.index;
  });
}

/** Rows inside the last 30 minutes (inclusive of the cutoff). */
export function pruneMonitorWindow(rows: readonly MonitorSample[], nowSec: number): MonitorSample[] {
  const cutoff = nowSec - MONITOR_WINDOW_S;
  return rows.filter((row) => row.ts >= cutoff);
}

/** Keep only the newest `maxPerClient` rows for each client (input sorted asc). */
export function capMonitorRows(
  rows: readonly MonitorSample[],
  maxPerClient = MONITOR_MAX_ROWS_PER_CLIENT
): MonitorSample[] {
  if (rows.length === 0) return [];
  const seen = new Map<string, number>();
  const kept: MonitorSample[] = [];
  for (let i = rows.length - 1; i >= 0; i -= 1) {
    const row = rows[i];
    const key = monitorClientKey(row);
    const count = seen.get(key) ?? 0;
    if (count >= maxPerClient) continue;
    seen.set(key, count + 1);
    kept.push(row);
  }
  kept.reverse();
  return kept;
}

/**
 * Merge history with live rows: dedupe by (client, ts), drop everything older
 * than the 30-minute window, sort by ts and cap per-client memory.
 */
export function mergeMonitorSamples(
  existing: readonly MonitorSample[],
  incoming: readonly MonitorSample[],
  nowSec: number
): MonitorSample[] {
  const byKey = new Map<string, MonitorSample>();
  for (const row of existing) byKey.set(monitorSampleKey(row), row);
  for (const row of incoming) byKey.set(monitorSampleKey(row), row);
  const cutoff = nowSec - MONITOR_WINDOW_S;
  const merged = [...byKey.values()].filter((row) => row.ts >= cutoff);
  return capMonitorRows(sortMonitorSamples(merged));
}

// ────────────────────────────── health ──

/** `ping_dut_loss` / `ping_wan_loss` are fractions 0..1; exactly 1.0 = total failure. */
export function linkState(loss: number | null | undefined): LinkState {
  const value = finiteOrNull(loss);
  if (value === null) return 'unknown';
  return value < 1 ? 'ok' : 'fail';
}

export function dnsState(dnsOk: boolean | null | undefined): LinkState {
  if (dnsOk === true) return 'ok';
  if (dnsOk === false) return 'fail';
  return 'unknown';
}

/**
 * HTTP connectivity: any HTTP response (any status code - even 4xx/5xx) proves
 * the HTTP path is reachable. Elapsed time with no status records a failed attempt.
 */
export function httpState(
  httpCode: number | null | undefined,
  elapsedMs?: number | null
): LinkState {
  const code = finiteOrNull(httpCode);
  if (code !== null && code > 0) return 'ok';
  return finiteOrNull(elapsedMs) === null ? 'unknown' : 'fail';
}

export function healthTone(
  sample: Pick<MonitorSample, 'ping_dut_loss' | 'ping_wan_loss'>
): HealthTone {
  const dut = linkState(sample.ping_dut_loss);
  const wan = linkState(sample.ping_wan_loss);
  // Red (WAN) wins when both links are down, so each client appears once.
  if (wan === 'fail') return 'wan';
  if (dut === 'fail') return 'dut';
  if (dut === 'ok' && wan === 'ok') return 'ok';
  return 'unknown';
}

/** CSS colour token for a health tone (used by lanes, sparklines and dots). */
export function healthColor(tone: HealthTone): string {
  switch (tone) {
    case 'ok':
      return 'var(--green)';
    case 'dut':
      return 'var(--amber)';
    case 'wan':
      return 'var(--red)';
    default:
      return 'var(--dim)';
  }
}

/** i18n key for a health tone label. */
export function healthLabelKey(tone: HealthTone): string {
  switch (tone) {
    case 'ok':
      return 'mon_health_ok';
    case 'dut':
      return 'mon_health_dut';
    case 'wan':
      return 'mon_health_wan';
    default:
      return 'mon_health_unknown';
  }
}

/** Glyph used next to a health tone (shape redundancy for the colour). */
export function healthGlyph(tone: HealthTone): string {
  switch (tone) {
    case 'ok':
      return '✓';
    case 'dut':
      return '▲';
    case 'wan':
      return '✕';
    default:
      return '–';
  }
}

/** i18n key for a raw sample state (`online` / `offline` / `disconnect`). */
export function sampleStateKey(state: string): string | null {
  switch (state) {
    case 'online':
      return 'status_online';
    case 'offline':
      return 'status_offline';
    case 'disconnect':
      return 'status_disconnect';
    default:
      return null;
  }
}

export function worstHealthTone(a: HealthTone, b: HealthTone): HealthTone {
  return TONE_SEVERITY[a] >= TONE_SEVERITY[b] ? a : b;
}

export interface HealthSummary {
  total: number;
  /** Both links up. */
  ok: number;
  /** DUT link failed while WAN is fine (amber lanes). */
  dutOnly: number;
  /** WAN link failed, regardless of DUT (red lanes; includes both-down). */
  wanBroken: number;
  /** No failure seen but at least one link has no reading. */
  unknown: number;
  /** Clients whose DUT link failed (per-link count; includes both-down). */
  dutFails: number;
  /** Clients whose WAN link failed (per-link count; equals wanBroken). */
  wanFails: number;
  /** `ok / (total - unknown)` as a percentage, or null without probe results. */
  rate: number | null;
}

export function emptyHealthSummary(): HealthSummary {
  return { total: 0, ok: 0, dutOnly: 0, wanBroken: 0, unknown: 0, dutFails: 0, wanFails: 0, rate: null };
}

/** Summarize the latest sample of each client (pass one latest sample per client). */
export function summarizeHealth(latest: Iterable<MonitorSample>): HealthSummary {
  const out = emptyHealthSummary();
  for (const sample of latest) {
    out.total += 1;
    const tone = healthTone(sample);
    if (tone === 'ok') out.ok += 1;
    else if (tone === 'dut') out.dutOnly += 1;
    else if (tone === 'wan') out.wanBroken += 1;
    else out.unknown += 1;
    if (linkState(sample.ping_dut_loss) === 'fail') out.dutFails += 1;
    if (linkState(sample.ping_wan_loss) === 'fail') out.wanFails += 1;
  }
  out.rate = resultPercentage(out.ok, out.total - out.unknown);
  return out;
}

// ────────────────────────────── throughput helpers ──

/**
 * The backend's `rx_bps` / `tx_bps` fields are BYTES per second, not bits per
 * second, despite the `_bps` name: `MonitorSampler._fill_rates` derives them
 * from the `/proc/net/dev` byte counters as `(bytes_now - bytes_prev) / elapsed`
 * (`monitor.py`), and the backend tests pin that (e.g. 1000 bytes over 5 s →
 * 200.0). The server does not convert them; every user-facing Mbps value in
 * this UI converts here (× 8 / 1,000,000).
 */
export const BYTES_PER_SEC_TO_MBPS = 8 / 1_000_000;

/** Raw backend throughput in BYTES per second: rx_bps + tx_bps (null if neither). */
export function throughputBytesPerSec(
  sample: Pick<MonitorSample, 'rx_bps' | 'tx_bps'>
): number | null {
  const rx = finiteOrNull(sample.rx_bps);
  const tx = finiteOrNull(sample.tx_bps);
  if (rx === null && tx === null) return null;
  return (rx ?? 0) + (tx ?? 0);
}

/** Convert a backend bytes/s reading to megabits per second (× 8 / 1,000,000). */
export function bytesPerSecToMbps(bytesPerSec: number): number {
  return bytesPerSec * BYTES_PER_SEC_TO_MBPS;
}

/**
 * User-facing client throughput in Mbps: (rx_bps + tx_bps) bytes/s × 8 / 1e6.
 * Every throughput consumer (sparkline, expanded RX/TX charts, K3 lanes and
 * their tooltips, the expanded "Current throughput" readout) goes through this
 * helper so the unit can never drift apart again.
 */
export function throughputMbps(
  sample: Pick<MonitorSample, 'rx_bps' | 'tx_bps'>
): number | null {
  const bytesPerSec = throughputBytesPerSec(sample);
  return bytesPerSec === null ? null : bytesPerSecToMbps(bytesPerSec);
}

/** One direction (RX or TX) in Mbps, converting the backend bytes/s reading. */
export function directionMbps(
  sample: Pick<MonitorSample, 'rx_bps' | 'tx_bps'>,
  direction: 'rx' | 'tx'
): number | null {
  const raw = finiteOrNull(direction === 'rx' ? sample.rx_bps : sample.tx_bps);
  return raw === null ? null : bytesPerSecToMbps(raw);
}

/** Total bytes moved by the client (rx_bytes + tx_bytes) from its latest sample. */
export function totalBytes(sample: Pick<MonitorSample, 'rx_bytes' | 'tx_bytes'>): number | null {
  const rx = finiteOrNull(sample.rx_bytes);
  const tx = finiteOrNull(sample.tx_bytes);
  if (rx === null && tx === null) return null;
  return (rx ?? 0) + (tx ?? 0);
}

// ────────────────────────────── per-client rows ──

export interface ClientMonitorRow {
  key: string;
  device_id: string;
  client_type: MonitorClientType;
  index: number;
  iface: string;
  mac: string;
  ip: string;
  state: string;
  /** Newest sample for this client in the window. */
  latest: MonitorSample;
  /** All samples in the window, ascending by ts. */
  history: MonitorSample[];
  health: HealthTone;
  dut: LinkState;
  wan: LinkState;
  dns: LinkState;
  totalBytes: number | null;
  throughputMbps: number | null;
  lastTs: number;
}

/**
 * Collapse the sample stream into one row per client (latest reading + full
 * history), ordered by the caller's device order, wireless before wired, index.
 * Clients without any sample in the window are not invented.
 */
export function buildClientRows(
  samples: readonly MonitorSample[],
  deviceOrder: readonly string[] = []
): ClientMonitorRow[] {
  const grouped = new Map<string, MonitorSample[]>();
  for (const sample of samples) {
    const key = monitorClientKey(sample);
    const list = grouped.get(key);
    if (list) list.push(sample);
    else grouped.set(key, [sample]);
  }
  const order = new Map(deviceOrder.map((id, index) => [id, index]));
  const rows: ClientMonitorRow[] = [];
  for (const [key, list] of grouped) {
    const history = [...list].sort((a, b) => a.ts - b.ts);
    const latest = history[history.length - 1];
    rows.push({
      key,
      device_id: latest.device_id,
      client_type: latest.client_type,
      index: latest.index,
      iface: latest.iface,
      mac: latest.mac,
      ip: latest.ip,
      state: latest.state,
      latest,
      history,
      health: healthTone(latest),
      dut: linkState(latest.ping_dut_loss),
      wan: linkState(latest.ping_wan_loss),
      dns: dnsState(latest.dns_ok),
      totalBytes: totalBytes(latest),
      throughputMbps: throughputMbps(latest),
      lastTs: latest.ts,
    });
  }
  rows.sort((a, b) => {
    const da = order.get(a.device_id) ?? Number.MAX_SAFE_INTEGER;
    const db = order.get(b.device_id) ?? Number.MAX_SAFE_INTEGER;
    if (da !== db) return da - db;
    if (a.device_id !== b.device_id) return a.device_id < b.device_id ? -1 : 1;
    const ta = TYPE_ORDER[a.client_type] ?? 2;
    const tb = TYPE_ORDER[b.client_type] ?? 2;
    if (ta !== tb) return ta - tb;
    return a.index - b.index;
  });
  return rows;
}

/**
 * Keep only samples that belong to the clients that currently exist.
 *
 * `samples` is a 30-minute history: rows of a deleted client stay in the
 * window and were counted as live clients by `buildClientRows` /
 * `aggregateMonitor` (e.g. 15 clients shown while only 2 existed).
 * `liveClients` maps each live client key (`monitorClientKey`) to its MAC
 * (lowercase, `''` when unknown). Rows whose key is not live are dropped.
 * When both sides know a MAC they must match — samples from an older
 * generation of a client that reused the same index are not attributed to the
 * new client either.
 */
export function filterLiveClientSamples(
  samples: readonly MonitorSample[],
  liveClients: ReadonlyMap<string, string>,
  inventoryKnown: (sample: MonitorSample) => boolean = () => true
): MonitorSample[] {
  const out: MonitorSample[] = [];
  for (const sample of samples) {
    if (!inventoryKnown(sample)) {
      out.push(sample);
      continue;
    }
    const key = monitorClientKey(sample);
    if (!liveClients.has(key)) continue;
    const liveMac = (liveClients.get(key) ?? '').toLowerCase();
    const sampleMac = (sample.mac ?? '').toLowerCase();
    if (liveMac && sampleMac && liveMac !== sampleMac) continue;
    out.push(sample);
  }
  return out;
}

// ────────────────────────────── series builders ──

/**
 * Downsample-safe client throughput series in Mbps (`rx`, `tx`, or their sum).
 * The backend readings are bytes/s; `directionMbps` / `throughputMbps` convert
 * them to true Mbps for the expanded charts.
 */
export function throughputSeries(
  history: readonly MonitorSample[],
  direction: 'rx' | 'tx' | 'total'
): ChartPoint[] {
  return history.map((sample) => ({
    x: sample.ts,
    y: direction === 'total' ? throughputMbps(sample) : directionMbps(sample, direction),
  }));
}

/** RTT series in ms for the WAN or DUT ping. */
export function rttSeries(
  history: readonly MonitorSample[],
  which: 'wan' | 'dut'
): ChartPoint[] {
  return history.map((sample) => ({
    x: sample.ts,
    y: which === 'wan' ? finiteOrNull(sample.ping_wan_rtt) : finiteOrNull(sample.ping_dut_rtt),
  }));
}

/** WAN packet-loss series in percent (0–100). */
export function wanLossSeries(history: readonly MonitorSample[]): ChartPoint[] {
  return history.map((sample) => {
    const loss = finiteOrNull(sample.ping_wan_loss);
    return { x: sample.ts, y: loss === null ? null : loss * 100 };
  });
}

// ────────────────────────────── aggregate ──

export interface MonitorAggregate {
  /** Sum of `tx_rate` across every client in the round (undefined readings skipped). */
  rateSeries: ChartPoint[];
  /** Mean WAN RTT (ms) across clients in the round. */
  wanRttSeries: ChartPoint[];
  /** Mean WAN packet loss (%) across clients in the round. */
  wanLossSeries: ChartPoint[];
  /** Per-round share (%) of clients whose DUT probe succeeded (loss < 100%). */
  dutOkSeries: ChartPoint[];
  /** Per-round share (%) of clients whose WAN/public probe succeeded. */
  wanOkSeries: ChartPoint[];
  /** Per-round share (%) of clients whose DNS lookup succeeded. */
  dnsOkSeries: ChartPoint[];
  /** Per-round share (%) of clients that received an HTTP response. */
  httpOkSeries: ChartPoint[];
  latestTs: number | null;
  latestRate: number | null;
  latestWanRtt: number | null;
  latestWanLoss: number | null;
  summary: HealthSummary;
  totalSamples: number;
}

function lastY(points: readonly ChartPoint[]): number | null {
  if (points.length === 0) return null;
  return points[points.length - 1].y;
}

function resultPercentage(ok: number, measured: number): number | null {
  return measured > 0 ? (ok / measured) * 100 : null;
}

function countProbe(tally: { ok: number; measured: number }, state: LinkState): void {
  if (state === 'unknown') return;
  tally.measured += 1;
  if (state === 'ok') tally.ok += 1;
}

/**
 * One pass over the sorted samples: per-round rate / WAN stats plus the four
 * connectivity shares (DUT / WAN / DNS / HTTP — the four configured probes).
 * Each client with a result counts once per probe per round. A round without a
 * result leaves a gap. The latest-sample health summary (DUT + WAN) is `summary`.
 */
export function aggregateMonitor(samples: readonly MonitorSample[]): MonitorAggregate {
  const byTs = new Map<number, MonitorSample[]>();
  for (const sample of samples) {
    const list = byTs.get(sample.ts);
    if (list) list.push(sample);
    else byTs.set(sample.ts, [sample]);
  }
  const timestamps = [...byTs.keys()].sort((a, b) => a - b);
  const rateSeries: ChartPoint[] = [];
  const wanRttSeries: ChartPoint[] = [];
  const wanLossSeries: ChartPoint[] = [];
  const dutOkSeries: ChartPoint[] = [];
  const wanOkSeries: ChartPoint[] = [];
  const dnsOkSeries: ChartPoint[] = [];
  const httpOkSeries: ChartPoint[] = [];

  for (const ts of timestamps) {
    const round = byTs.get(ts) ?? [];
    let rateSum = 0;
    let rateCount = 0;
    let rttSum = 0;
    let rttCount = 0;
    let lossSum = 0;
    let lossCount = 0;
    const dut = { ok: 0, measured: 0 };
    const wan = { ok: 0, measured: 0 };
    const dns = { ok: 0, measured: 0 };
    const http = { ok: 0, measured: 0 };
    for (const sample of round) {
      const rate = finiteOrNull(sample.tx_rate);
      if (rate !== null) {
        rateSum += rate;
        rateCount += 1;
      }
      const rtt = finiteOrNull(sample.ping_wan_rtt);
      if (rtt !== null) {
        rttSum += rtt;
        rttCount += 1;
      }
      const loss = finiteOrNull(sample.ping_wan_loss);
      if (loss !== null) {
        lossSum += loss;
        lossCount += 1;
      }
      countProbe(dut, linkState(sample.ping_dut_loss));
      countProbe(wan, linkState(sample.ping_wan_loss));
      countProbe(dns, dnsState(sample.dns_ok));
      countProbe(http, httpState(sample.http_code, sample.http_ms));
    }
    rateSeries.push({ x: ts, y: rateCount > 0 ? rateSum : null });
    wanRttSeries.push({ x: ts, y: rttCount > 0 ? rttSum / rttCount : null });
    wanLossSeries.push({ x: ts, y: lossCount > 0 ? (lossSum / lossCount) * 100 : null });
    dutOkSeries.push({ x: ts, y: resultPercentage(dut.ok, dut.measured) });
    wanOkSeries.push({ x: ts, y: resultPercentage(wan.ok, wan.measured) });
    dnsOkSeries.push({ x: ts, y: resultPercentage(dns.ok, dns.measured) });
    httpOkSeries.push({ x: ts, y: resultPercentage(http.ok, http.measured) });
  }

  // Latest-sample snapshot = the per-client state map after the last round.
  const latestSamples = new Map<string, MonitorSample>();
  for (const sample of samples) latestSamples.set(monitorClientKey(sample), sample);
  const summary = summarizeHealth(latestSamples.values());

  return {
    rateSeries,
    wanRttSeries,
    wanLossSeries,
    dutOkSeries,
    wanOkSeries,
    dnsOkSeries,
    httpOkSeries,
    latestTs: timestamps.length > 0 ? timestamps[timestamps.length - 1] : null,
    latestRate: lastY(rateSeries),
    latestWanRtt: lastY(wanRttSeries),
    latestWanLoss: lastY(wanLossSeries),
    summary,
    totalSamples: samples.length,
  };
}

// ────────────────────────────── K3 lane points ──

export interface LanePoint {
  x: number;
  /** Client throughput in Mbps, or null when the trace should break. */
  y: number | null;
  tone: HealthTone;
}

/**
 * Convert one client's history into at most `maxPoints` lane points for the
 * K3 trace band. Buckets keep the last timestamp, average the throughput and
 * take the worst health tone (so a short WAN outage stays red after
 * downsampling). Offline/disconnect readings with a hard link failure keep a
 * baseline point so the trace visibly turns red before the client drops out;
 * readings with no failure signal break the trace instead.
 */
export function buildLanePoints(
  history: readonly MonitorSample[],
  maxPoints = 96
): LanePoint[] {
  const raw: LanePoint[] = history.map((sample) => {
    const tone = healthTone(sample);
    const up = sample.state === '' || sample.state === 'online';
    // True Mbps: the raw backend values are bytes/s (see throughput helpers).
    const mbps = throughputMbps(sample) ?? 0;
    if (!up && tone !== 'wan' && tone !== 'dut') return { x: sample.ts, y: null, tone };
    return { x: sample.ts, y: mbps, tone };
  });
  const limit = Math.max(2, Math.floor(maxPoints));
  if (raw.length <= limit) return raw;
  const bucketSize = Math.ceil(raw.length / limit);
  const out: LanePoint[] = [];
  for (let i = 0; i < raw.length; i += bucketSize) {
    const bucket = raw.slice(i, i + bucketSize);
    const isLastBucket = i + bucketSize >= raw.length;
    let sum = 0;
    let count = 0;
    let tone: HealthTone = 'ok';
    for (const point of bucket) {
      if (point.y !== null) {
        sum += point.y;
        count += 1;
      }
      // Older buckets keep the worst tone so a short outage stays visible
      // after downsampling; the newest bucket ends on the latest reading so a
      // recovery is reflected immediately at the tip of the trace.
      if (!isLastBucket) tone = worstHealthTone(tone, point.tone);
    }
    if (isLastBucket) tone = bucket[bucket.length - 1].tone;
    out.push({
      x: bucket[bucket.length - 1].x,
      y: count > 0 ? sum / count : null,
      tone,
    });
  }
  return out;
}

// ────────────────────────────── formatting ──

export function formatLinkRate(mbps: number | null | undefined): string {
  if (mbps === null || mbps === undefined || !Number.isFinite(mbps)) return '—';
  return `${mbps >= 100 ? mbps.toFixed(0) : mbps.toFixed(1)} Mbps`;
}

export function formatMbps(mbps: number | null | undefined): string {
  if (mbps === null || mbps === undefined || !Number.isFinite(mbps)) return '—';
  const trim = (value: number, digits: number): string => {
    const fixed = value.toFixed(digits);
    return fixed.includes('.') ? fixed.replace(/0+$/, '').replace(/\.$/, '') : fixed;
  };
  if (mbps >= 1000) return `${trim(mbps / 1000, 2)} Gbps`;
  if (mbps >= 100) return `${trim(mbps, 0)} Mbps`;
  if (mbps >= 10) return `${trim(mbps, 1)} Mbps`;
  return `${trim(mbps, 2)} Mbps`;
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  if (value >= 100) return `${value.toFixed(0)} ms`;
  return `${value.toFixed(1)} ms`;
}

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return `${value.toFixed(digits)}%`;
}

/** Health rate percentage: integer when exact, one decimal otherwise (99.5% never rounds up to 100%). */
export function formatHealthRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined || !Number.isFinite(rate)) return '—';
  const rounded = Math.round(rate * 10) / 10;
  return `${rounded % 1 === 0 ? rounded.toFixed(0) : rounded.toFixed(1)}%`;
}

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  if (value < 1024) return `${Math.round(value)} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let scaled = value / 1024;
  let unit = 0;
  while (scaled >= 1024 && unit < units.length - 1) {
    scaled /= 1024;
    unit += 1;
  }
  return `${scaled >= 100 ? scaled.toFixed(0) : scaled.toFixed(1)} ${units[unit]}`;
}
