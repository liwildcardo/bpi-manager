/** Small formatting helpers shared across panels (mirrors desktop formatting). */

export const BAND_LABELS: Record<string, string> = {
  '2g': '2.4GHz',
  '5g': '5GHz',
  '6g': '6GHz',
};

export function bandLabel(band: string): string {
  return BAND_LABELS[band] ?? band;
}

/** CapturePanel._format_size equivalent: B / KB / MB with 1 decimal. */
export function formatSize(sizeBytes: number): string {
  if (sizeBytes <= 0) return '0 B';
  if (sizeBytes >= 1_000_000) return `${(sizeBytes / 1_000_000).toFixed(1)} MB`;
  if (sizeBytes >= 1_000) return `${(sizeBytes / 1_000).toFixed(1)} KB`;
  return `${sizeBytes} B`;
}

/** SystemPanel uptime format: "1d 2h 3m". */
export function formatUptime(uptimeSeconds: number): string {
  const totalMinutes = Math.floor(uptimeSeconds / 60);
  const m = totalMinutes % 60;
  const h = Math.floor(totalMinutes / 60) % 24;
  const d = Math.floor(totalMinutes / 60 / 24);
  return `${d}d ${h}h ${m}m`;
}

/** Log timestamp → HH:MM:SS (accepts epoch seconds/ms or ISO string). */
export function formatLogTime(ts: string | number): string {
  let date: Date;
  if (typeof ts === 'number') {
    date = new Date(ts > 1e12 ? ts : ts * 1000);
  } else {
    const parsed = Date.parse(ts);
    date = Number.isNaN(parsed) ? new Date() : new Date(parsed);
  }
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}
