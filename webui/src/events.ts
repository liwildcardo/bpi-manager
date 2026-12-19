/**
 * SSE client for GET /api/events with automatic reconnection.
 *
 * One aggregated stream for the whole fleet. Every per-device event carries
 * `device_id`; fleet-level events (scope / fleet) carry no device.
 *
 * Message shapes:
 *   {type:"log", ts, level:"INFO"|"WARN"|"ERROR", text, device_id?}
 *   {type:"job", job_id, kind, state, result?, error?, device_id?}
 *   {type:"state", ...AppState, device_id?}
 *   {type:"vifs", items: VifStatus[], device_id?}
 *   {type:"wired", items: WiredClientStatus[], device_id?}
 *   {type:"capture-stats", iface, state, packets, size_bytes, channel?, device_id?}
 *   {type:"scan", radio, aps: ApInfo[], device_id?}
 *   {type:"sim-progress", client_type, running, rows: SimRow[], device_id?}
 *   {type:"monitor", device_id, rows: Record<string, unknown>[]}
 *   {type:"scope", ids: string[]}
 *   {type:"fleet"}
 */

import { notifyJobEvent, type AppState, type ApInfo, type CaptureState, type JobInfo, type SimClientType, type SimRow, type VifStatus, type WiredClientStatus } from './api';

export interface LogEvent {
  type: 'log';
  device_id?: string;
  ts: string | number;
  level: 'INFO' | 'WARN' | 'ERROR';
  text: string;
  key?: string;
  params?: Record<string, string | number>;
}

export interface JobEvent {
  type: 'job';
  device_id?: string;
  job_id: string;
  kind: string;
  state: JobInfo['state'];
  result?: unknown;
  error?: JobInfo['error'];
  progress?: number;
}

export interface StateEvent extends AppState {
  type: 'state';
  device_id?: string;
}

export interface VifsEvent {
  type: 'vifs';
  device_id?: string;
  items: VifStatus[];
}

export interface WiredEvent {
  type: 'wired';
  device_id?: string;
  items: WiredClientStatus[];
}

export interface CaptureStatsEvent {
  type: 'capture-stats';
  device_id?: string;
  iface: string;
  state: CaptureState;
  packets: number;
  size_bytes: number;
  channel?: number;
}

export interface ScanEvent {
  type: 'scan';
  device_id?: string;
  radio: string;
  aps: ApInfo[];
}

export interface SimProgressEvent {
  type: 'sim-progress';
  device_id?: string;
  client_type: SimClientType;
  running: boolean;
  rows: SimRow[];
}

/** Live monitor sample batch for one device (only in-scope devices are pushed). */
export interface MonitorEvent {
  type: 'monitor';
  device_id: string;
  rows: Record<string, unknown>[];
}

/** The backend mirror of the global scope changed (echo or external change). */
export interface ScopeEvent {
  type: 'scope';
  ids: string[];
}

/** The device inventory changed (add / update / remove): re-fetch fleet state. */
export interface FleetEvent {
  type: 'fleet';
}

export type SseEvent =
  | LogEvent
  | JobEvent
  | StateEvent
  | VifsEvent
  | WiredEvent
  | CaptureStatsEvent
  | ScanEvent
  | SimProgressEvent
  | MonitorEvent
  | ScopeEvent
  | FleetEvent;

type Handler<E extends SseEvent = SseEvent> = (event: E) => void;

const handlers = new Map<string, Set<Handler>>();

/** Subscribe to one event type. Returns an unsubscribe function. */
export function on<T extends SseEvent['type']>(
  type: T,
  handler: (event: Extract<SseEvent, { type: T }>) => void
): () => void {
  let set = handlers.get(type);
  if (!set) {
    set = new Set();
    handlers.set(type, set);
  }
  set.add(handler as Handler);
  return () => {
    set!.delete(handler as Handler);
  };
}

function dispatch(event: SseEvent): void {
  // Keep the job registry in api.ts up to date so waitForJob resolves instantly.
  if (event.type === 'job') {
    notifyJobEvent({
      id: event.job_id,
      kind: event.kind,
      state: event.state,
      result: event.result,
      error: event.error,
      progress: event.progress,
    });
  }
  const set = handlers.get(event.type);
  if (set) {
    for (const fn of set) fn(event);
  }
}

let source: EventSource | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let started = false;

function connect(): void {
  if (source) {
    source.close();
    source = null;
  }
  const es = new EventSource('/api/events');
  source = es;

  es.onmessage = (e: MessageEvent<string>) => {
    try {
      const msg = JSON.parse(e.data) as SseEvent;
      if (msg && typeof msg.type === 'string') dispatch(msg);
    } catch {
      /* ignore malformed frames */
    }
  };

  es.onerror = () => {
    // EventSource retries on transient errors by itself; only reconnect
    // after the connection was fully closed.
    if (es.readyState === EventSource.CLOSED) {
      es.close();
      if (source === es) source = null;
      if (!reconnectTimer) {
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          connect();
        }, 3000);
      }
    }
  };
}

/** Start the SSE connection (idempotent). */
export function startEvents(): void {
  if (started) return;
  started = true;
  connect();
}

/** Stop the SSE connection (used on shutdown). */
export function stopEvents(): void {
  started = false;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (source) {
    source.close();
    source = null;
  }
}
