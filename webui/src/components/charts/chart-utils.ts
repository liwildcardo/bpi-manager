/**
 * Pure geometry helpers for the dependency-free SVG charts (Task 12).
 *
 * Nothing here touches React or the DOM: series preparation, downsampling,
 * axis domains and path builders are plain functions so LineChart and
 * Sparkline stay small and the same gap/downsample semantics apply to both.
 */

export interface ChartPoint {
  x: number;
  y: number | null;
}

export interface PixelPoint {
  x: number;
  y: number;
}

/** Return the value when it is a finite number, else null (NaN/Infinity → gap). */
export function finiteOrNull(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/** Sort a copy by x ascending; non-finite x values are dropped. */
export function sortPoints(points: readonly ChartPoint[]): ChartPoint[] {
  return points
    .filter((point) => Number.isFinite(point.x))
    .map((point) => ({ x: point.x, y: finiteOrNull(point.y) }))
    .sort((a, b) => a.x - b.x);
}

/**
 * Bucket-average a series down to at most `maxPoints` points.
 *
 * x = the last timestamp in the bucket, y = the mean of the non-null readings
 * (null when the bucket has no reading at all, preserving gaps). Averages are
 * only used for display; raw samples remain untouched in the data layer.
 */
export function downsamplePoints(points: readonly ChartPoint[], maxPoints: number): ChartPoint[] {
  const sorted = sortPoints(points);
  const limit = Math.max(2, Math.floor(maxPoints));
  if (sorted.length <= limit) return sorted;
  const bucketSize = Math.ceil(sorted.length / limit);
  const out: ChartPoint[] = [];
  for (let i = 0; i < sorted.length; i += bucketSize) {
    const bucket = sorted.slice(i, i + bucketSize);
    let sum = 0;
    let count = 0;
    for (const point of bucket) {
      if (point.y !== null) {
        sum += point.y;
        count += 1;
      }
    }
    out.push({
      x: bucket[bucket.length - 1].x,
      y: count > 0 ? sum / count : null,
    });
  }
  return out;
}

/**
 * Split a series into contiguous pixel runs, breaking at null readings so a
 * gap stays a gap instead of being bridged by a fake line.
 */
export function segmentPixels(
  points: readonly ChartPoint[],
  xOf: (x: number) => number,
  yOf: (y: number) => number
): PixelPoint[][] {
  const out: PixelPoint[][] = [];
  let current: PixelPoint[] = [];
  for (const point of points) {
    if (point.y === null) {
      if (current.length > 0) {
        out.push(current);
        current = [];
      }
      continue;
    }
    current.push({ x: xOf(point.x), y: yOf(point.y) });
  }
  if (current.length > 0) out.push(current);
  return out;
}

/** SVG path data for the given contiguous runs (`M`/`L` only). */
export function linePath(segments: readonly (readonly PixelPoint[])[]): string {
  return segments
    .map((segment) =>
      segment
        .map((point, index) => `${index === 0 ? 'M' : 'L'}${point.x.toFixed(2)} ${point.y.toFixed(2)}`)
        .join(' ')
    )
    .filter(Boolean)
    .join(' ');
}

/** Closed area path under each run, down to `baseY` (for the soft fill). */
export function areaPath(segments: readonly (readonly PixelPoint[])[], baseY: number): string {
  return segments
    .map((segment) => {
      if (segment.length === 0) return '';
      const first = segment[0];
      const last = segment[segment.length - 1];
      const top = segment
        .map((point, index) => `${index === 0 ? 'M' : 'L'}${point.x.toFixed(2)} ${point.y.toFixed(2)}`)
        .join(' ');
      return `${top} L${last.x.toFixed(2)} ${baseY.toFixed(2)} L${first.x.toFixed(2)} ${baseY.toFixed(2)} Z`;
    })
    .filter(Boolean)
    .join(' ');
}

/** A "nice" axis step (1 / 2 / 2.5 / 5 / 10 × 10ⁿ) for roughly `count` ticks. */
export function niceStep(span: number, count: number): number {
  const raw = span / Math.max(1, count);
  if (!(raw > 0) || !Number.isFinite(raw)) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const normalized = raw / magnitude;
  const factor = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 2.5 ? 2.5 : normalized <= 5 ? 5 : 10;
  return factor * magnitude;
}

/**
 * Resolve a chart axis domain from the finite values, rounding outwards to nice
 * steps. `fixedMin` / `fixedMax` pin one or both ends (e.g. 0–100 % for health).
 */
export function niceDomain(
  values: readonly number[],
  count = 4,
  fixedMin?: number,
  fixedMax?: number
): [number, number] {
  let min = Infinity;
  let max = -Infinity;
  for (const value of values) {
    if (!Number.isFinite(value)) continue;
    if (value < min) min = value;
    if (value > max) max = value;
  }
  let lo = Number.isFinite(min) ? min : 0;
  let hi = Number.isFinite(max) ? max : 1;
  if (fixedMin !== undefined) lo = fixedMin;
  if (fixedMax !== undefined) hi = fixedMax;
  // Expand degenerate/empty domains before choosing the tick step — otherwise
  // a pinned 0 with a narrow value range (e.g. WAN RTT 14–17 ms) would keep a
  // step chosen for the un-pinned span and produce 0 / 4.25 / 8.5 ticks.
  if (!(hi > lo)) {
    if (fixedMin !== undefined && fixedMax !== undefined) {
      hi = lo + 1;
    } else if (fixedMin !== undefined) {
      hi = lo + (Math.abs(lo) > 0 ? Math.abs(lo) * 0.1 : 1);
    } else if (fixedMax !== undefined) {
      lo = hi - (Math.abs(hi) > 0 ? Math.abs(hi) * 0.1 : 1);
    } else {
      const pad = Math.abs(lo) > 0 ? Math.abs(lo) * 0.1 : 1;
      lo -= pad;
      hi += pad;
    }
  }
  // Choose the step from the final (pinned) span, then round only the
  // unpinned ends outwards to that step.
  const step = niceStep(hi - lo, count);
  if (fixedMin === undefined) lo = Math.floor(lo / step) * step;
  if (fixedMax === undefined) hi = Math.ceil(hi / step) * step;
  if (!(hi > lo)) hi = lo + step;
  return [lo, hi];
}

/**
 * Tick values inside an already-nice [lo, hi] domain: step from `lo` by a nice
 * step instead of splitting the span into a fixed count of equal intervals.
 * The latter gives labels like 0 / 3.75 / 7.5 / 11.25 / 15 whenever the rounded
 * upper bound is not `count × step`. The exact top endpoint is appended when
 * the last step falls clearly short of it (e.g. a pinned non-nice max).
 */
export function axisTicks(lo: number, hi: number, count = 4): number[] {
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || !(hi > lo)) {
    return [lo, hi].filter((value) => Number.isFinite(value));
  }
  const step = niceStep(hi - lo, count);
  if (!(step > 0) || !Number.isFinite(step)) return [lo, hi];
  const epsilon = step * 1e-6;
  const ticks: number[] = [];
  for (let i = 0; i < 16; i += 1) {
    const value = lo + step * i;
    if (value > hi + epsilon) break;
    ticks.push(value);
  }
  if (ticks.length < 2) return [lo, hi];
  const last = ticks[ticks.length - 1];
  if (hi - last > step * 0.25) ticks.push(hi);
  return ticks;
}

/** Compact tick label for axes without a caller-supplied formatter. */
export function formatTick(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1000) {
    const k = value / 1000;
    const fixed = abs >= 10000 ? k.toFixed(0) : k.toFixed(1);
    return `${fixed.endsWith('.0') ? fixed.slice(0, -2) : fixed}k`;
  }
  if (abs >= 100) return value.toFixed(0);
  if (abs >= 10) {
    const fixed = value.toFixed(1);
    return fixed.endsWith('.0') ? fixed.slice(0, -2) : fixed;
  }
  return value.toFixed(2).replace(/\.?0+$/, '');
}
