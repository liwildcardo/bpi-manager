/**
 * Global device-scope state — pure reducers, no React.
 *
 * The scope is the set of "lit" channels in the channel strip (the one and
 * only control surface for device selection). It is global frontend state;
 * `fleet-context.tsx` mirrors every change to the backend via
 * `POST /api/fleet/scope`.
 *
 * Rules (design spec §5.2):
 *   - `toggleDevice`: a lit channel is removed ("关闭"); a closed channel is
 *     added back (selected). Relative order is preserved; additions append.
 *     A toggle changes the scope explicitly, so it clears any solo `restore`
 *     point: a remembered pre-solo scope must never turn a later plain
 *     toggle into a false "solo" state (e.g. solo d1 from [d1,d2], close d1,
 *     enable d2 → d2 must NOT look soloed / restore [d1,d2]).
 *   - `soloDevice`: narrow to exactly one device and remember the previous
 *     scope in `restore`. Calling it again while that device is the only one
 *     in scope restores the remembered scope. When already soloed on one
 *     device, soloing another keeps the ORIGINAL remembered scope (switching
 *     solo targets must not overwrite it with the single current id):
 *     `[d1,d2,d3]` --solo d1--> ids `[d1]`, restore `[d1,d2,d3]`;
 *     --solo d2--> ids `[d2]`, restore still `[d1,d2,d3]`.
 *     When not already soloed, the current ids become the restore point.
 *     `restore === null` means "not soloed"; `restore === []` is a real
 *     remembered scope (the empty one).
 *   - `selectAll`: every known device, `restore` cleared.
 *   - `selectOnline`: every online device, `restore` cleared.
 *   - `pruneScope`: devices removed from the inventory disappear from both
 *     `ids` and `restore` (other ids keep their order).
 *
 * Every reducer returns a fresh state when something changed and the input
 * state unchanged otherwise; none of them mutate their input.
 */

export interface ScopeState {
  ids: string[];
  restore: string[] | null;
}

export const emptyScope: ScopeState = { ids: [], restore: null };

function dedupe(ids: readonly string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const id of ids) {
    if (typeof id !== 'string' || id.length === 0 || seen.has(id)) continue;
    seen.add(id);
    out.push(id);
  }
  return out;
}

function sameIds(a: readonly string[], b: readonly string[]): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

/**
 * Remove a device from scope; add it back when it is currently closed.
 * Any remembered solo scope is dropped: after an explicit toggle the current
 * scope is user-chosen state, not a solo that should be "restored".
 */
export function toggleDevice(s: ScopeState, id: string): ScopeState {
  if (!id) return s;
  if (s.ids.includes(id)) {
    return { ids: s.ids.filter((x) => x !== id), restore: null };
  }
  return { ids: [...s.ids, id], restore: null };
}

/**
 * Narrow the scope to one device, remembering the previous scope.
 * Clicking solo again on the sole scoped device restores that scope.
 */
export function soloDevice(s: ScopeState, id: string): ScopeState {
  if (!id) return s;
  if (s.ids.length === 1 && s.ids[0] === id) {
    // Already soloed on this device: restore the remembered scope when there
    // is one (an empty array is a valid remembered scope). Otherwise no-op.
    if (s.restore !== null) return { ids: [...s.restore], restore: null };
    return s;
  }
  // Already soloed on a different device (`restore !== null`): keep the
  // original pre-solo scope while moving the solo target, so toggling back
  // still restores every device that was lit before the first solo.
  if (s.ids.length === 1 && s.restore !== null) {
    return { ids: [id], restore: s.restore };
  }
  return { ids: [id], restore: [...s.ids] };
}

/** Drop devices that are no longer part of the inventory from both lists. */
export function pruneScope(s: ScopeState, allIds: string[]): ScopeState {
  const valid = new Set(allIds);
  const ids = dedupe(s.ids).filter((id) => valid.has(id));
  const restore = s.restore === null ? null : dedupe(s.restore).filter((id) => valid.has(id));
  const idsSame = sameIds(ids, s.ids);
  const restoreSame =
    restore === s.restore || (restore !== null && s.restore !== null && sameIds(restore, s.restore));
  if (idsSame && restoreSame) return s;
  return { ids, restore };
}

/** Select every device in the inventory (clears any solo restore point). */
export function selectAll(_s: ScopeState, allIds: string[]): ScopeState {
  return { ids: dedupe(allIds), restore: null };
}

/** Select every online device (clears any solo restore point). */
export function selectOnline(_s: ScopeState, onlineIds: string[]): ScopeState {
  return { ids: dedupe(onlineIds), restore: null };
}
