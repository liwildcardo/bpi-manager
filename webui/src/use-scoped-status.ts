/**
 * Scope-aware client-status state shared by the Wireless and Wired pages
 * (Task 10).
 *
 * The pages show one merged table over every device in scope. This hook owns
 * that merged view:
 *   - on scope entry it seeds a device's rows with `GET …/status`;
 *   - SSE batches (`vifs` / `wired`, tagged with `device_id`) replace that
 *     device's rows as they arrive;
 *   - devices that leave scope drop their rows and their selection;
 *   - checkbox selection is keyed by device, index and MAC, and exposed grouped
 *     per device so callers can fan out per-device index lists.
 *
 * Loads are guarded by a per-device token + the current scope so a slow
 * response for a device that left (or was superseded by an SSE push) can
 * never resurrect stale rows.
 */

import { useCallback, useEffect, useMemo, useRef, useState, type Key } from 'react';

/** Composite row key: the same VIF / wired index exists on every device. */
export function clientRowKey(deviceId: string, index: number, mac: string): string {
  return `${deviceId}:${index}:${(mac ?? '').replace(/[^0-9a-f]/gi, '').toLowerCase()}`;
}

type ClientIdentity = { index: number; macaddr: string };
type InventoryStatus = 'ready' | 'error';

export interface ScopedStatusOptions<T extends ClientIdentity> {
  /** Ids currently in scope, in scope order. */
  scopedIds: string[];
  /** Fetch the current rows of one device (`GET …/status`). */
  load: (deviceId: string) => Promise<T[]>;
  /** Subscribe to this page's device-tagged SSE batch; returns unsubscribe. */
  subscribe: (handler: (deviceId: string, items: T[]) => void) => () => void;
}

export interface ScopedStatusResult<T extends ClientIdentity> {
  /** Merged rows in scope order, each tagged with its `device_id`. */
  rows: (T & { device_id: string })[];
  /** Re-fetch one device's rows (keeps the current rows on failure). */
  reload: (deviceId: string) => Promise<void>;
  /** Re-fetch several devices in parallel; resolves when all settled. */
  reloadMany: (deviceIds: string[]) => Promise<void>;
  /** Replace one device's rows directly (e.g. a refresh response). */
  replaceDevice: (deviceId: string, items: T[]) => void;
  /** Selected composite keys (always pruned to rows that still exist). */
  selectedKeys: string[];
  setSelectedKeys: (keys: Key[]) => void;
  /** Selected indices grouped per device, in row order. */
  selectedByDevice: Map<string, number[]>;
  /**
   * True once every in-scope device's initial status load has settled
   * (success or failure) or an SSE batch for it arrived. Lets callers tell
   * "no clients" apart from "inventory not loaded yet".
   */
  settled: boolean;
  /** Only a successful status snapshot can establish that a client is absent. */
  statusByDevice: Record<string, InventoryStatus | undefined>;
}

export function useScopedStatus<T extends ClientIdentity>(
  options: ScopedStatusOptions<T>
): ScopedStatusResult<T> {
  const { scopedIds } = options;
  // Latest callbacks/scope for effects that must not re-subscribe or re-run on
  // every render (the pages pass fresh closures each time).
  const optsRef = useRef(options);
  optsRef.current = options;
  const scopeRef = useRef<string[]>(scopedIds);
  scopeRef.current = scopedIds;
  const scopeKey = scopedIds.join('\u0001');

  const [rowsByDevice, setRowsByDevice] = useState<Record<string, T[]>>({});
  const [statusByDevice, setStatusByDevice] = useState<Record<string, InventoryStatus>>({});
  const [selectedKeys, setSelectedKeysState] = useState<string[]>([]);
  // Per-device load token: bumped by every load and invalidated by SSE. A
  // response is applied only while its token is still current.
  const tokenRef = useRef<Record<string, number>>({});
  const seqRef = useRef(0);
  // Scope membership from the previous scope effect run.
  const prevScopeRef = useRef<string[]>([]);

  const markStatus = useCallback((deviceId: string, status: InventoryStatus) => {
    setStatusByDevice((prev) => (prev[deviceId] === status ? prev : { ...prev, [deviceId]: status }));
  }, []);

  // ── Scope membership: drop what left, seed what entered ──
  useEffect(() => {
    const prev = prevScopeRef.current;
    prevScopeRef.current = scopedIds;
    const wanted = new Set(scopedIds);

    const left = prev.filter((id) => !wanted.has(id));
    if (left.length > 0) {
      for (const id of left) delete tokenRef.current[id];
      setStatusByDevice((current) =>
        Object.fromEntries(Object.entries(current).filter(([id]) => wanted.has(id)))
      );
      setRowsByDevice((current) => {
        let changed = false;
        const next: Record<string, T[]> = {};
        for (const [id, items] of Object.entries(current)) {
          if (wanted.has(id)) next[id] = items;
          else changed = true;
        }
        return changed ? next : current;
      });
    }

    for (const id of scopedIds) {
      if (prev.includes(id)) continue;
      const token = (seqRef.current += 1);
      tokenRef.current[id] = token;
      void optsRef.current
        .load(id)
        .then((items) => {
          if (tokenRef.current[id] !== token || !scopeRef.current.includes(id)) return;
          delete tokenRef.current[id];
          setRowsByDevice((current) => ({ ...current, [id]: items }));
          markStatus(id, 'ready');
        })
        .catch(() => {
          if (tokenRef.current[id] !== token || !scopeRef.current.includes(id)) return;
          delete tokenRef.current[id];
          // No rows for a device whose status fetch failed (usually offline):
          // the table simply shows nothing for it until an SSE batch or an
          // explicit refresh fills it in.
          markStatus(id, 'error');
        });
    }
    // `scopeKey` is the membership identity; the callbacks live in `optsRef`.
  }, [scopeKey, markStatus]);

  // ── SSE: replace the device's rows in place ──
  useEffect(() => {
    return optsRef.current.subscribe((deviceId, items) => {
      if (!scopeRef.current.includes(deviceId)) return;
      // The pushed batch is at least as fresh as a GET snapshot still in
      // flight for this device: discard that response.
      delete tokenRef.current[deviceId];
      setRowsByDevice((current) => ({ ...current, [deviceId]: items }));
      markStatus(deviceId, 'ready');
    });
  }, [markStatus]);

  const replaceDevice = useCallback((deviceId: string, items: T[]) => {
    if (!scopeRef.current.includes(deviceId)) return;
    delete tokenRef.current[deviceId];
    setRowsByDevice((current) => ({ ...current, [deviceId]: items }));
    markStatus(deviceId, 'ready');
  }, [markStatus]);

  const reload = useCallback(async (deviceId: string): Promise<void> => {
    if (!scopeRef.current.includes(deviceId)) return;
    const token = (seqRef.current += 1);
    tokenRef.current[deviceId] = token;
    try {
      const items = await optsRef.current.load(deviceId);
      if (tokenRef.current[deviceId] !== token || !scopeRef.current.includes(deviceId)) return;
      delete tokenRef.current[deviceId];
      setRowsByDevice((current) => ({ ...current, [deviceId]: items }));
      markStatus(deviceId, 'ready');
    } catch {
      // Keep the current view on a failed status probe.
      if (tokenRef.current[deviceId] !== token || !scopeRef.current.includes(deviceId)) return;
      delete tokenRef.current[deviceId];
      markStatus(deviceId, 'error');
    }
  }, [markStatus]);

  const reloadMany = useCallback(
    async (deviceIds: string[]): Promise<void> => {
      await Promise.all(deviceIds.map((id) => reload(id)));
    },
    [reload]
  );

  // ── Derived merged rows + selection ──
  const rows = useMemo(() => {
    const out: (T & { device_id: string })[] = [];
    for (const id of scopeRef.current) {
      const items = rowsByDevice[id];
      if (!items || items.length === 0) continue;
      for (const item of items) out.push({ ...item, device_id: id });
    }
    return out;
    // `scopeRef.current` mirrors `scopeKey`; depending on the key keeps the
    // rows stable across unrelated device-state updates.
  }, [rowsByDevice, scopeKey]);

  const rowKeySet = useMemo(
    () => new Set(rows.map((row) => clientRowKey(row.device_id, row.index, row.macaddr))),
    [rows]
  );

  // Drop selected keys whose row vanished (deleted, refreshed away, or the
  // device left scope). Runs after `rows` changes only.
  useEffect(() => {
    setSelectedKeysState((prev) => {
      const next = prev.filter((key) => rowKeySet.has(key));
      return next.length === prev.length ? prev : next;
    });
  }, [rowKeySet]);

  const setSelectedKeys = useCallback((keys: Key[]) => {
    setSelectedKeysState(keys.map((key) => String(key)));
  }, []);

  const validSelectedKeys = useMemo(
    () => selectedKeys.filter((key) => rowKeySet.has(key)), [selectedKeys, rowKeySet]
  );
  const selectedByDevice = useMemo(() => {
    const groups = new Map<string, number[]>();
    if (validSelectedKeys.length === 0) return groups;
    const wanted = new Set(validSelectedKeys);
    for (const row of rows) {
      if (!wanted.has(clientRowKey(row.device_id, row.index, row.macaddr))) continue;
      const list = groups.get(row.device_id);
      if (list) list.push(row.index);
      else groups.set(row.device_id, [row.index]);
    }
    return groups;
  }, [rows, validSelectedKeys]);

  const settled = useMemo(
    () => scopedIds.every((id) => statusByDevice[id] !== undefined),
    [scopedIds, statusByDevice]
  );

  return {
    rows,
    reload,
    reloadMany,
    replaceDevice,
    selectedKeys: validSelectedKeys,
    setSelectedKeys,
    selectedByDevice,
    settled,
    statusByDevice,
  };
}
