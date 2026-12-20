/**
 * Pure decision for the simulation table's "Clients" column and the panel's
 * summary ({devices} · {clients} · {running}).
 *
 * Kept out of SimulationTab.tsx so the node test (`scripts/simulation-count.test.mjs`)
 * can exercise it without a React test runner.
 */

export interface ClientCountRow {
  /** Client rows of the latest simulation progress snapshot. */
  rows: readonly unknown[];
  /** Last start result for the selected client type (fanout entry), if any. */
  outcome?: {
    state: 'done' | 'error';
    result?: { started?: unknown; queued?: unknown } | null;
  } | null;
  /** `running` flag of the latest progress snapshot. */
  running: boolean;
  /** Last non-empty settled status (kept after every finished row was deleted). */
  lastKind?: unknown;
  /** Clients of the selected type that exist on the device (VIFs / wired). */
  availableClients: number;
}

function countOf(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

/**
 * - live/known simulation rows win (their count drops when finished entries
 *   are deleted — a deleted run must not fall back to the old start count);
 * - a failed start has no client count (`null` -> dash);
 * - a run whose rows are all gone shows 0 (not the original start count);
 * - a just-started run whose progress has not arrived yet shows started+queued;
 * - an idle device (hydration said "running: false, rows: []") shows how many
 *   clients of the selected type it actually has. The old code showed 0 here
 *   even though the device had VIFs (the reported "1.1 has 5 wireless clients
 *   but the simulation page says 0" bug).
 */
export function clientCountFor(row: ClientCountRow): number | null {
  if (row.rows.length > 0) return row.rows.length;
  if (row.outcome?.state === 'error') return null;
  const result = row.outcome?.state === 'done' ? (row.outcome.result ?? null) : null;
  if (row.running || row.lastKind) return 0;
  if (result) return countOf(result.started) + countOf(result.queued);
  return row.availableClients;
}
