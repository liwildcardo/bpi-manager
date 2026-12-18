/**
 * REST API client and shared data types for the BPi VIF Manager web UI.
 *
 * Contract: every REST response is wrapped as
 *   { ok: true,  data: T }
 *   { ok: false, error: { stage?: string, message: string } }
 * Slow operations return data = { job_id } and are tracked via GET /api/jobs/{id}
 * and SSE `job` events.
 */

// ────────────────────────────── Data types (snake_case, mirrors backend models.py) ──

export interface RadioInfo {
  name: string; // UCI wifi-device name, e.g. "radio0"
  band: string; // "2g" | "5g" | "6g" | "unknown"
  channel: number;
  htmode: string;
  device_path: string;
  display_name: string; // e.g. "radio0 (2.4G ch6)"
}

export interface ApInfo {
  ssid: string;
  bssid: string;
  channel: number;
  signal: number; // dBm
  encryption: string; // display label
  frequency: number; // MHz
  uci_encryption: string; // e.g. "psk2", "sae", "none"
}

export type ClientState = 'online' | 'offline' | 'disconnect';

export interface VifStatus {
  index: number;
  radio_name: string;
  ssid: string;
  bssid: string;
  ip_address: string;
  state: ClientState;
  macaddr: string;
  band: string; // "2g" | "5g" | "6g"
}

export interface WiredClientStatus {
  index: number;
  macaddr: string;
  vlan_id: number | null;
  ip_address: string;
  state: ClientState;
}

export type CaptureState = 'capturing' | 'stopped' | 'idle';

export interface CaptureStatus {
  iface: string;
  state: CaptureState;
  channel: number;
  bandwidth?: string;
  packets: number;
  size_bytes: number;
}

export interface Locks {
  vif: boolean;
  wired: boolean;
  lan_ip: boolean;
}

export interface PollIntervals {
  vif_interval: number;
  wired_interval: number;
}

export interface AppState {
  connected: boolean;
  host: string;
  last_host: string;
  username: string;
  radios: RadioInfo[];
  max_stas: number;
  vif_indices: Record<string, number[]>;
  locks: Locks;
  poll: PollIntervals;
  captures: CaptureStatus[];
  language: 'en' | 'zh';
  /** Relative name of the default capture save dir (resolved against the tool folder). */
  default_save_dir?: string;
  /** Absolute path the relative default name resolves to on this PC. */
  default_save_dir_resolved?: string;
}

export interface BoardInfo {
  model: string;
  kernel: string;
  release: { distribution: string; version: string };
}

export interface SystemInfoData {
  board: BoardInfo;
  info: {
    uptime: number; // seconds
    load: number[]; // [load1, load5, load15] raw load averages (ubus Q16 normalized at collection)
    memory: { total: number; available: number }; // bytes
    root: { total: number; free: number }; // KiB (df output)
  };
  temperatures: { cpu: number; wifi_2g: number; wifi_5g: number };
  fan: { visible: boolean; mode: 'auto' | 'on' | 'off'; enable: number; pwm: number };
  lan_ip: string;
}

export type JobState = 'queued' | 'running' | 'done' | 'error' | 'cancelled';

export interface JobError {
  stage?: string;
  message: string;
}

export interface JobInfo {
  id: string;
  kind: string;
  state: JobState;
  result?: unknown;
  error?: JobError | string;
  progress?: number;
}

export interface LogEntry {
  ts: string | number;
  level: 'INFO' | 'WARN' | 'ERROR';
  text: string;
}

// ────────────────────────────── Error handling ──

export class ApiError extends Error {
  stage?: string;
  /** True when the request never reached the server (network/parse failure). */
  network = false;

  constructor(message: string, stage?: string) {
    super(message);
    this.name = 'ApiError';
    this.stage = stage;
  }
}

export function jobErrorToApiError(job: JobInfo): ApiError {
  const err = job.error;
  if (typeof err === 'string') return new ApiError(err);
  if (err && typeof err === 'object') return new ApiError(err.message ?? 'Job failed', err.stage);
  return new ApiError('Job failed');
}

// ────────────────────────────── Core request ──

interface Envelope<T> {
  ok: boolean;
  data?: T;
  error?: JobError;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch (e) {
    const err = new ApiError(e instanceof Error ? e.message : String(e));
    err.network = true;
    throw err;
  }
  let body: Envelope<T>;
  try {
    body = (await res.json()) as Envelope<T>;
  } catch {
    const err = new ApiError(`HTTP ${res.status}`);
    err.network = true;
    throw err;
  }
  if (!body.ok || body.data === undefined) {
    throw new ApiError(body.error?.message ?? `HTTP ${res.status}`, body.error?.stage);
  }
  return body.data;
}

function post<T>(path: string, payload?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
}

// ────────────────────────────── Jobs ──

interface JobRef {
  job_id: string;
}

export function getJob(jobId: string): Promise<JobInfo> {
  return request<JobInfo>(`/api/jobs/${encodeURIComponent(jobId)}`);
}

type JobListener = (job: JobInfo) => void;

const jobListeners = new Set<JobListener>();
const finishedJobs = new Map<string, JobInfo>();

/** Called by the SSE layer for every `job` event. */
export function notifyJobEvent(job: JobInfo): void {
  const terminal = job.state === 'done' || job.state === 'error' || job.state === 'cancelled';
  if (terminal) finishedJobs.set(job.id, job);
  for (const fn of jobListeners) fn(job);
}

/**
 * Wait for a job to reach a terminal state via SSE `job` events,
 * with polling of GET /api/jobs/{id} as a fallback.
 * Resolves with the JobInfo on success, rejects with ApiError otherwise.
 */
export function waitForJob(jobId: string, timeoutMs = 600_000): Promise<JobInfo> {
  return new Promise<JobInfo>((resolve, reject) => {
    let settled = false;

    const finish = (job: JobInfo) => {
      if (settled) return;
      settled = true;
      jobListeners.delete(onEvent);
      clearInterval(poll);
      clearTimeout(timer);
      if (job.state === 'done') resolve(job);
      else reject(jobErrorToApiError(job));
    };

    const onEvent: JobListener = (job) => {
      if (job.id === jobId) finish(job);
    };

    const poll = setInterval(() => {
      getJob(jobId)
        .then((job) => {
          if (job.state === 'done' || job.state === 'error' || job.state === 'cancelled') finish(job);
        })
        .catch(() => {
          /* transient polling failure – keep waiting */
        });
    }, 1000);

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      jobListeners.delete(onEvent);
      clearInterval(poll);
      reject(new ApiError('Job timed out'));
    }, timeoutMs);

    // The SSE event may already have arrived before we started listening.
    const seen = finishedJobs.get(jobId);
    if (seen) {
      finish(seen);
      return;
    }
    jobListeners.add(onEvent);
  });
}

/** Run a slow operation: start it and wait for its job to complete. */
async function runJob(
  start: () => Promise<JobRef>,
  onProgress?: (job: JobInfo) => void
): Promise<JobInfo> {
  const ref = await start();
  if (onProgress) {
    const listener: JobListener = (job) => {
      if (job.id === ref.job_id) onProgress(job);
    };
    jobListeners.add(listener);
    try {
      return await waitForJob(ref.job_id);
    } finally {
      jobListeners.delete(listener);
    }
  }
  return waitForJob(ref.job_id);
}

// ────────────────────────────── Endpoints ──

export function apiConnect(host: string, username: string, password: string): Promise<JobInfo> {
  return runJob(() => post<JobRef>('/api/connect', { host, username, password }));
}

export function apiDisconnect(): Promise<unknown> {
  return post('/api/disconnect');
}

export function apiGetState(): Promise<AppState> {
  return request<AppState>('/api/state');
}

export function apiGetSystemInfo(): Promise<SystemInfoData> {
  return request<SystemInfoData>('/api/system/info');
}

export function apiSetFan(mode: 'auto' | 'on' | 'off'): Promise<unknown> {
  return post('/api/system/fan', { mode });
}

export function apiSetLanIp(ip: string): Promise<JobInfo> {
  return runJob(() => post<JobRef>('/api/system/lan-ip', { ip }));
}

export function apiInstallPackages(
  files: File[],
  onProgress?: (job: JobInfo) => void
): Promise<JobInfo> {
  const form = new FormData();
  for (const f of files) form.append('files', f, f.name);
  return runJob(() => request<JobRef>('/api/system/packages', { method: 'POST', body: form }), onProgress);
}

export function apiScan(radioName: string): Promise<JobInfo> {
  return runJob(() => request<JobRef>(`/api/scan?radio=${encodeURIComponent(radioName)}`));
}

export interface CreateVifsPayload {
  radio_name: string;
  ssid: string;
  bssid: string;
  encryption: string;
  key: string;
  count: number;
}

export function apiCreateVifs(payload: CreateVifsPayload): Promise<JobInfo> {
  return runJob(() => post<JobRef>('/api/vifs', payload));
}

export function apiDeleteVifs(payload: { indices: number[] } | { all: true }): Promise<JobInfo> {
  return runJob(() => post<JobRef>('/api/vifs/delete', payload));
}

export function apiReconnectVifs(indices: number[]): Promise<JobInfo> {
  return runJob(() => post<JobRef>('/api/vifs/reconnect', { indices }));
}

export function apiRefreshVifs(): Promise<{ vif_indices: Record<string, number[]> }> {
  return post<{ vif_indices: Record<string, number[]> }>('/api/vifs/refresh');
}

export function apiGetVifStatus(): Promise<VifStatus[]> {
  return request<VifStatus[]>('/api/vifs/status');
}

export function apiCreateWired(count: number, vlanId?: number): Promise<JobInfo> {
  return runJob(() => post<JobRef>('/api/wired', vlanId === undefined ? { count } : { count, vlan_id: vlanId }));
}

export function apiDeleteWired(payload: { indices: number[] } | { all: true }): Promise<JobInfo> {
  return runJob(() => post<JobRef>('/api/wired/delete', payload));
}

export function apiRefreshWired(): Promise<WiredClientStatus[]> {
  return post<WiredClientStatus[]>('/api/wired/refresh');
}

export function apiGetWiredStatus(): Promise<WiredClientStatus[]> {
  return request<WiredClientStatus[]>('/api/wired/status');
}

export function apiSetPollInterval(target: 'vif' | 'wired', seconds: number): Promise<unknown> {
  return post('/api/poll/interval', { target, seconds });
}

export interface CaptureBandConfig {
  channel: number;
  bandwidth: string;
}

export function apiStartCapture(
  saveDir: string,
  bands: { '2g'?: CaptureBandConfig; '5g'?: CaptureBandConfig }
): Promise<{ ifaces: string[] }> {
  return post<{ ifaces: string[] }>('/api/capture/start', { save_dir: saveDir, bands });
}

export function apiStopCapture(payload: { iface: string } | { all: true }): Promise<unknown> {
  return post('/api/capture/stop', payload);
}

export function apiGetCaptureStatus(): Promise<CaptureStatus[]> {
  return request<CaptureStatus[]>('/api/capture/status');
}

export function apiSetLanguage(lang: 'en' | 'zh'): Promise<unknown> {
  return post('/api/language', { lang });
}

export async function apiShutdown(): Promise<void> {
  try {
    await post('/api/shutdown');
  } catch (e) {
    // The server closes the connection while shutting down; a dropped
    // response means cleanup + shutdown already started.
    if (e instanceof ApiError && e.network) return;
    throw e;
  }
}

/** Announce a (re)loaded page; cancels any pending auto-shutdown. */
export function apiHello(): Promise<unknown> {
  return post('/api/hello');
}

/** Fire-and-forget "the tab is really going away" beacon (sendBeacon on unload). */
export function apiGoodbye(): void {
  try {
    if (navigator.sendBeacon('/api/goodbye', '')) return;
  } catch {
    /* fall through to fetch */
  }
  void fetch('/api/goodbye', { method: 'POST', keepalive: true }).catch(() => undefined);
}

// ────────────────────────────── Business simulation ──

export type SimClientType = 'wired' | 'wireless';

export type SimState = 'queued' | 'running' | 'success' | 'failed' | 'stopped';

export interface SimRow {
  index: number;
  iface: string;
  mac: string;
  ip: string;
  state: SimState;
  bytes: number;
  speed_bps: number;
}

export interface SimStatus {
  running: boolean;
  rows: SimRow[];
}

export function apiStartSimulation(payload: {
  type: string;
  url: string;
  rate_limit_mbps: number;
  indices: number[] | 'all';
  client_type: SimClientType;
}): Promise<{ started: number; queued: number; skipped: number }> {
  return post('/api/simulation/start', payload);
}

export function apiStopSimulation(clientType: SimClientType): Promise<{ stopped: number }> {
  return post('/api/simulation/stop', { client_type: clientType });
}

export function apiGetSimulationStatus(clientType: SimClientType): Promise<SimStatus> {
  return request<SimStatus>(`/api/simulation/status?client_type=${encodeURIComponent(clientType)}`);
}

export function apiDeleteSimulationRow(index: number, clientType: SimClientType): Promise<{ deleted: boolean }> {
  return post('/api/simulation/row/delete', { index, client_type: clientType });
}

// ────────────────────────────── Local filesystem browsing ──

export interface DirListing {
  path: string;
  parent: string | null;
  dirs: string[];
}

export function apiGetDirRoots(): Promise<{ roots: string[] }> {
  return request('/api/fs/dirs');
}

export function apiListDir(path: string): Promise<DirListing> {
  return request(`/api/fs/dirs?path=${encodeURIComponent(path)}`);
}
