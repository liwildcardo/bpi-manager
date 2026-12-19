/**
 * Device identity cell for the merged (multi-device) client tables and the
 * wireless "solo one device first" hint.
 *
 * Every device gets a short colour bar (identity only, never status) from a
 * six-colour palette. The index comes from the inventory order so adjacent
 * channels differ and the colour stays stable while the device exists; an id
 * without an inventory row falls back to a stable hash.
 */

import type { DeviceState } from '../fleet-api';
import { useFleet } from '../fleet-context';

/** Must match the `--dev-1` … `--dev-6` tokens in styles.css. */
export const DEVICE_COLOR_COUNT = 6;

export function deviceColorIndex(devices: DeviceState[], deviceId: string): number {
  const index = devices.findIndex((d) => d.id === deviceId);
  if (index >= 0) return index % DEVICE_COLOR_COUNT;
  let hash = 0;
  for (let i = 0; i < deviceId.length; i += 1) {
    hash = (hash * 31 + deviceId.charCodeAt(i)) >>> 0;
  }
  return hash % DEVICE_COLOR_COUNT;
}

/** Display name for a device: name → host → id (never empty). */
export function deviceLabel(device: DeviceState | undefined, fallbackId: string): string {
  if (!device) return fallbackId;
  return device.name?.trim() || device.host?.trim() || device.id || fallbackId;
}

export interface DeviceTagProps {
  deviceId: string;
}

export default function DeviceTag({ deviceId }: DeviceTagProps): JSX.Element {
  const { device, fleet } = useFleet();
  const record = device(deviceId);
  const palette = deviceColorIndex(fleet.devices, deviceId) + 1;
  const name = record?.name?.trim() ?? '';
  const host = record?.host?.trim() ?? '';
  const label = name || host || deviceId;
  // A second line is only useful when the name does not already say the host.
  const sub = name && host && host !== name ? host : '';
  const title = record
    ? `${name || host || record.id}${name && host ? ` · ${host}` : ''} · ${record.id}`
    : deviceId;

  return (
    <span className="devtag" data-device-tag={deviceId} title={title}>
      <span className={`devtag__bar devtag__bar--${palette}`} aria-hidden="true" />
      <span className="devtag__text">
        <span className="devtag__label">{label}</span>
        {sub ? <span className="devtag__host mono">{sub}</span> : null}
      </span>
    </span>
  );
}
