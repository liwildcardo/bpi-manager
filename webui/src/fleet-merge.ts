/**
 * Pure merge helper for `GET /api/fleet/state` snapshots (see FleetProvider).
 *
 * SSE `state` frames and the 12 s visible-tab poll can race: a poll started
 * before a state frame may resolve after it with an older session snapshot.
 * Every SSE `state` frame bumps a per-device version counter; a device whose
 * counter changed while the GET was in flight keeps its live session fields
 * (`connected`, `vif_indices`, `radios`, ...) and only refreshes the inventory
 * fields from the response.
 */

import type { DeviceState } from './fleet-api';

/** Per-device version counters, stamped on every SSE `state` frame. */
export type StateVersions = Readonly<Record<string, number>>;

/**
 * Merge an incoming fleet-state snapshot into the live device list.
 *
 * `versionAtStart` is the counter snapshot captured before the request was
 * issued and `versionNow` is read when it resolves. For a device whose counter
 * changed in between, the response's session fields may be older than the SSE
 * patch already applied, so only inventory fields (`id`, `name`, `host`,
 * `username`, `online`) are refreshed from the response. Devices that were not
 * patched, and devices not yet in the live list, take the response as-is;
 * devices absent from the response are dropped (removed from inventory).
 */
export function mergeFleetSnapshot(
  current: readonly DeviceState[],
  incoming: readonly DeviceState[],
  versionAtStart: StateVersions,
  versionNow: StateVersions
): DeviceState[] {
  const liveById = new Map(current.map((device) => [device.id, device]));
  return incoming.map((server) => {
    const live = liveById.get(server.id);
    if (!live) return server;
    if ((versionNow[server.id] ?? 0) === (versionAtStart[server.id] ?? 0)) return server;
    return {
      ...live,
      id: server.id,
      name: server.name,
      host: server.host,
      username: server.username,
      online: server.online,
    };
  });
}
