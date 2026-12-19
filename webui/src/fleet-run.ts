/**
 * In-browser fan-out helper for scope actions (Task 10).
 *
 * Fleet routes designed for multi-device work (simulation, export) fan out on
 * the backend, but the per-device client routes (`/vifs/delete`,
 * `/wired/refresh`, `/poll/interval`, …) are still one request per device.
 * Scope-aware pages therefore run the same call against every scoped device
 * in batches of `concurrency` and show one combined result.
 *
 * One device failing must never abort the batch or reject the whole call: the
 * promise always resolves with one entry per requested id, in request order.
 */

/** Outcome of one device inside a `runAcross` fan-out. */
export interface RunResult<T> {
  id: string;
  ok: boolean;
  value?: T;
  error?: string;
}

/** Human-readable error text for a rejected task (never throws itself). */
export function runErrorText(reason: unknown): string {
  if (reason instanceof Error) {
    return reason.message || reason.name || 'Error';
  }
  if (typeof reason === 'string') return reason || 'Error';
  if (reason && typeof reason === 'object' && 'message' in reason) {
    const message = (reason as { message?: unknown }).message;
    if (typeof message === 'string' && message) return message;
  }
  try {
    return JSON.stringify(reason) ?? String(reason);
  } catch {
    return String(reason);
  }
}

/**
 * Run `fn(id)` for every id in batches of `concurrency` (default 4), using
 * `Promise.allSettled` inside each batch so a single rejection is captured as
 * `{ok: false, error}` instead of rejecting the fan-out. Batches run in order;
 * `results` always mirrors the order of `ids`.
 */
export async function runAcross<T>(
  ids: string[],
  fn: (id: string) => Promise<T>,
  concurrency = 4
): Promise<RunResult<T>[]> {
  const batchSize = Math.max(1, Math.floor(Number.isFinite(concurrency) ? concurrency : 4));
  const results: RunResult<T>[] = [];

  for (let start = 0; start < ids.length; start += batchSize) {
    const batch = ids.slice(start, start + batchSize);
    // Wrap each call in a promise so a synchronous throw from `fn` is captured
    // by `allSettled` too (and does not skip the remaining devices).
    const settled = await Promise.allSettled(
      batch.map((id) => Promise.resolve().then(() => fn(id)))
    );
    settled.forEach((outcome, index) => {
      const id = batch[index];
      if (outcome.status === 'fulfilled') {
        results.push({ id, ok: true, value: outcome.value });
      } else {
        results.push({ id, ok: false, error: runErrorText(outcome.reason) });
      }
    });
  }

  return results;
}
