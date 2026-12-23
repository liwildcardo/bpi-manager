/**
 * Shared live monitor-samples store for the Monitor page and the overview K3
 * trace band (Task 12).
 *
 * Lifecycle:
 *   - on mount and on every scope change: `GET /api/monitor/samples` seeds the
 *     last 30 minutes for the in-scope devices (`bucket: 5`);
 *   - one SSE `monitor` subscription appends live batches whose `device_id` is
 *     in scope (the backend only pushes in-scope devices; we still check);
 *   - every row is kept only while it is inside the sliding 30-minute window,
 *     sorted by `ts`, deduped by (client, ts) and capped per client;
 *   - a 15 s timer prunes the window even when no new samples arrive.
 *   - rows are limited to the clients that currently exist: the live VIF /
 *     wired client status lists (same `useScopedStatus` source as the client
 *     pages) say which clients are real right now. Samples of deleted clients
 *     stay in the 30-minute store, and must not be counted as live clients
 *     (or attributed to a re-created client that reused the same index).
 *
 * `reload()` re-fetches the history for the current scope (retry / refresh);
 * live rows that arrived while the request was in flight are merged, never
 * overwritten.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { VifStatus, WiredClientStatus } from './api';
import { on } from './events';
import {
  apiGetMonitorSamples,
  apiGetVifStatus,
  apiGetWiredStatus,
  type MonitorSample,
} from './fleet-api';
import {
  MONITOR_BUCKET_S,
  MONITOR_WINDOW_S,
  filterLiveClientSamples,
  mergeMonitorSamples,
  monitorClientKey,
  monitorErrorText,
  normalizeMonitorRows,
  pruneMonitorWindow,
} from './monitor-data';
import { useScopedStatus } from './use-scoped-status';

const SCOPE_JOIN = '\u0001';
const PRUNE_INTERVAL_MS = 15_000;

// Stable SSE subscribers (useScopedStatus captures the callback on mount).
const subscribeVifs = (handler: (deviceId: string, items: VifStatus[]) => void) =>
  on('vifs', (event) => {
    if (event.device_id) handler(event.device_id, event.items);
  });
const subscribeWired = (handler: (deviceId: string, items: WiredClientStatus[]) => void) =>
  on('wired', (event) => {
    if (event.device_id) handler(event.device_id, event.items);
  });

function parseScopeKey(key: string): string[] {
  return key ? key.split(SCOPE_JOIN).filter(Boolean) : [];
}

export interface MonitorSamplesState {
  /** Sorted ascending by ts; only in-scope devices and rows inside the window. */
  samples: MonitorSample[];
  /** True while a history request for the current scope is in flight. */
  loading: boolean;
  error: string | null;
  inventoryIncomplete: boolean;
  reload: () => void;
}

export function useMonitorSamples(scopedIds: string[]): MonitorSamplesState {
  const scopeKey = scopedIds.join(SCOPE_JOIN);
  // Latest in-scope set for the long-lived SSE handler (the handler itself is
  // subscribed once, not per scope change).
  const scopeRef = useRef<Set<string>>(new Set());
  const scopeSet = useMemo(() => new Set(parseScopeKey(scopeKey)), [scopeKey]);
  scopeRef.current = scopeSet;

  const [samples, setSamples] = useState<MonitorSample[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  // Which scope the latest history request settled for. Combined with
  // `loading`, this keeps the very first render after a scope change in the
  // loading state instead of flashing "no data" before the effect runs.
  const [settledKey, setSettledKey] = useState('');
  const requestSeq = useRef(0);

  // ── Current client inventory (what exists on the devices right now) ──
  // Deleted clients keep their rows in the 30-minute sample store; without
  // this the monitor page counts them as live clients (e.g. 15 shown vs 2).
  const vifs = useScopedStatus<VifStatus>({
    scopedIds,
    load: apiGetVifStatus,
    subscribe: subscribeVifs,
  });
  const wired = useScopedStatus<WiredClientStatus>({
    scopedIds,
    load: apiGetWiredStatus,
    subscribe: subscribeWired,
  });
  const clientsSettled = vifs.settled && wired.settled;
  const { statusByDevice: vifStatus } = vifs;
  const { statusByDevice: wiredStatus } = wired;
  const inventoryIncomplete = scopedIds.some(
    (id) => vifStatus[id] === 'error' || wiredStatus[id] === 'error'
  );
  const liveClients = useMemo(() => {
    const map = new Map<string, string>();
    for (const row of vifs.rows) {
      map.set(
        monitorClientKey({ device_id: row.device_id, client_type: 'wireless', index: row.index }),
        (row.macaddr ?? '').toLowerCase()
      );
    }
    for (const row of wired.rows) {
      map.set(
        monitorClientKey({ device_id: row.device_id, client_type: 'wired', index: row.index }),
        (row.macaddr ?? '').toLowerCase()
      );
    }
    return map;
  }, [vifs.rows, wired.rows]);

  const visibleSamples = useMemo(
    () => filterLiveClientSamples(samples, liveClients, (sample) => {
      const status = sample.client_type === 'wireless' ? vifStatus : wiredStatus;
      return status[sample.device_id] === 'ready';
    }),
    [samples, liveClients, vifStatus, wiredStatus]
  );

  // ── Seed history on mount / scope change / reload ──
  useEffect(() => {
    const ids = parseScopeKey(scopeKey);
    const inScope = new Set(ids);
    const seq = (requestSeq.current += 1);
    if (ids.length === 0) {
      setSamples((prev) => (prev.length === 0 ? prev : []));
      setLoading(false);
      setError(null);
      setSettledKey(scopeKey);
      return;
    }
    // Drop rows of devices that just left scope right away; keep live rows of
    // the new scope that may arrive before the history request settles.
    setSamples((prev) => {
      if (prev.length === 0) return prev;
      const next = prev.filter((row) => inScope.has(row.device_id));
      return next.length === prev.length ? prev : next;
    });
    setLoading(true);
    setError(null);
    const to = Date.now() / 1000;
    const from = to - MONITOR_WINDOW_S;
    apiGetMonitorSamples({ devices: ids, from, to, bucket: MONITOR_BUCKET_S })
      .then((rows) => {
        if (seq !== requestSeq.current) return;
        const history = normalizeMonitorRows(rows as unknown as Record<string, unknown>[]);
        setSamples((prev) => {
          const live = prev.filter((row) => inScope.has(row.device_id));
          return mergeMonitorSamples(live, history, Date.now() / 1000);
        });
        setError(null);
      })
      .catch((e: unknown) => {
        if (seq !== requestSeq.current) return;
        setError(monitorErrorText(e));
      })
      .finally(() => {
        if (seq === requestSeq.current) {
          setLoading(false);
          setSettledKey(scopeKey);
        }
      });
  }, [scopeKey, reloadTick]);

  // ── Live SSE batches ──
  useEffect(() => {
    // The backend publishes one event per device for the same sampling round;
    // collect them in a short window and merge/render once per round instead
    // of copying and sorting the whole 30-minute store once per device.
    let pending: MonitorSample[] = [];
    let timer: ReturnType<typeof setTimeout> | null = null;
    const flush = () => {
      timer = null;
      if (pending.length === 0) return;
      const queued = pending;
      pending = [];
      // Re-check scope at flush time: a scope change may have happened while
      // the batch was queued, and stale devices must not slip back in.
      const rows = queued.filter((row) => scopeRef.current.has(row.device_id));
      if (rows.length === 0) return;
      const now = Date.now() / 1000;
      setSamples((prev) => {
        const scoped = prev.filter((row) => scopeRef.current.has(row.device_id));
        return mergeMonitorSamples(scoped, rows, now);
      });
    };
    const off = on('monitor', (event) => {
      const deviceId = event.device_id;
      if (!deviceId || !scopeRef.current.has(deviceId)) return;
      const rawRows = Array.isArray(event.rows) ? event.rows : [];
      const rows = normalizeMonitorRows(rawRows, deviceId).filter((row) =>
        scopeRef.current.has(row.device_id)
      );
      if (rows.length === 0) return;
      pending.push(...rows);
      if (timer === null) timer = setTimeout(flush, 40);
    });
    return () => {
      off();
      if (timer !== null) clearTimeout(timer);
    };
  }, []);

  // ── Slide the 30-minute window even when no samples arrive ──
  useEffect(() => {
    const timer = setInterval(() => {
      const now = Date.now() / 1000;
      setSamples((prev) => {
        if (prev.length === 0) return prev;
        const next = pruneMonitorWindow(prev, now);
        return next.length === prev.length ? prev : next;
      });
    }, PRUNE_INTERVAL_MS);
    return () => clearInterval(timer);
  }, []);

  const reload = useCallback(() => {
    setReloadTick((tick) => tick + 1);
    void vifs.reloadMany(scopedIds);
    void wired.reloadMany(scopedIds);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reloadMany is stable
  }, [scopedIds, vifs.reloadMany, wired.reloadMany]);

  const pendingScope = scopeKey.length > 0 && settledKey !== scopeKey;

  return useMemo(
    () => ({
      samples: visibleSamples,
      loading: loading || pendingScope || !clientsSettled,
      error,
      inventoryIncomplete,
      reload,
    }),
    [visibleSamples, loading, pendingScope, clientsSettled, error, inventoryIncomplete, reload]
  );
}
