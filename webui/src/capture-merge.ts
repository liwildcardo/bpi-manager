/**
 * Pure merge helpers for SSE `capture-stats` frames (see CaptureTab).
 *
 * `channel` / `bandwidth` on a stats frame are optional and only trustworthy
 * when the channel is a positive number. A run that is no longer tracked on the
 * backend (cleared during shutdown / removal while a final stats frame is
 * emitted) used to fall back to `channel: 0, bandwidth: ""`, which flipped the
 * row's real channel to 0. The backend now omits the keys in that case; these
 * helpers also keep the previous row's values for older backends / partial
 * payloads.
 */

import type { CaptureStatus } from './api';

/** Fields an SSE `capture-stats` frame contributes to one capture row. */
export interface CaptureStatsPatch {
  iface: string;
  state: CaptureStatus['state'];
  packets: number;
  size_bytes: number;
  channel?: number;
  bandwidth?: string;
}

/** True when a stats frame carries a real capture channel (not the 0 fallback). */
export function hasRealChannel(event: Pick<CaptureStatsPatch, 'channel'>): boolean {
  return typeof event.channel === 'number' && event.channel > 0;
}

/**
 * Merge one SSE `capture-stats` frame into the row for its interface.
 *
 * The state / counters always come from the frame. The channel and bandwidth
 * only override the existing row when the frame carries a positive channel; a
 * `channel: 0` / absent / empty-bandwidth frame keeps the base row's values
 * instead of reverting them to 0 / "".
 */
export function mergeCaptureStatsRow(
  base: CaptureStatus | undefined,
  event: CaptureStatsPatch
): CaptureStatus {
  const realChannel = hasRealChannel(event);
  const channel = realChannel ? event.channel : undefined;
  const bandwidth =
    realChannel && typeof event.bandwidth === 'string' && event.bandwidth.length > 0
      ? event.bandwidth
      : undefined;
  return {
    iface: event.iface,
    state: event.state,
    channel: channel ?? base?.channel ?? 0,
    packets: event.packets,
    size_bytes: event.size_bytes,
    bandwidth: bandwidth ?? base?.bandwidth,
  };
}
