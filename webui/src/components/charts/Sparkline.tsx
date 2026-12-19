/**
 * Sparkline — tiny dependency-free SVG trend for table cells (Task 12).
 *
 * Auto-scales to its own readings, breaks at null gaps and draws a quiet
 * dashed baseline when there is no value yet. Pass `ariaLabel` when the trend
 * carries information not already present as text in the row.
 */

import { useMemo } from 'react';
import {
  areaPath,
  downsamplePoints,
  linePath,
  segmentPixels,
  type ChartPoint,
} from './chart-utils';

export interface SparklineProps {
  points: readonly ChartPoint[];
  color?: string;
  width?: number;
  height?: number;
  maxPoints?: number;
  strokeWidth?: number;
  /** Soft fill under the line (default true). */
  fill?: boolean;
  ariaLabel?: string;
  className?: string;
}

const PAD_X = 1.5;
const PAD_Y = 3;

export default function Sparkline({
  points,
  color = 'var(--cyan)',
  width = 96,
  height = 24,
  maxPoints = 60,
  strokeWidth = 1.4,
  fill = true,
  ariaLabel,
  className,
}: SparklineProps): JSX.Element {
  const layout = useMemo(() => {
    const sampled = downsamplePoints(points, maxPoints);
    let xMin = Infinity;
    let xMax = -Infinity;
    let yMin = Infinity;
    let yMax = -Infinity;
    for (const point of sampled) {
      if (point.x < xMin) xMin = point.x;
      if (point.x > xMax) xMax = point.x;
      if (point.y !== null) {
        if (point.y < yMin) yMin = point.y;
        if (point.y > yMax) yMax = point.y;
      }
    }
    if (!Number.isFinite(xMin) || !Number.isFinite(yMin)) return null;
    if (xMax - xMin < 1e-9) {
      xMin -= 0.5;
      xMax += 0.5;
    }
    const flat = yMax - yMin < 1e-9;
    const xOf = (x: number) => PAD_X + ((x - xMin) / (xMax - xMin)) * (width - PAD_X * 2);
    const yOf = (value: number) => {
      if (flat) return value === 0 ? height - PAD_Y : height / 2;
      return height - PAD_Y - ((value - yMin) / (yMax - yMin)) * (height - PAD_Y * 2);
    };
    const segments = segmentPixels(sampled, xOf, yOf);
    const lastSegment = segments.length > 0 ? segments[segments.length - 1] : null;
    return {
      segments,
      line: linePath(segments),
      area: fill ? areaPath(segments, height - 0.5) : '',
      lastDot: lastSegment && lastSegment.length > 1 ? lastSegment[lastSegment.length - 1] : null,
    };
  }, [points, width, height, maxPoints, fill]);

  return (
    <svg
      className={className ? `spark ${className}` : 'spark'}
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      data-sparkline="1"
      data-spark-empty={layout ? undefined : '1'}
      role={ariaLabel ? 'img' : undefined}
      aria-label={ariaLabel}
      aria-hidden={ariaLabel ? undefined : true}
    >
      {ariaLabel ? <title>{ariaLabel}</title> : null}
      {layout ? (
        <>
          {layout.area ? (
            <path d={layout.area} fill={color} fillOpacity={0.14} stroke="none" data-spark-area="1" />
          ) : null}
          {layout.line ? (
            <path
              d={layout.line}
              fill="none"
              stroke={color}
              strokeWidth={strokeWidth}
              strokeLinecap="round"
              strokeLinejoin="round"
              data-spark-line="1"
            />
          ) : null}
          {layout.segments.map((segment, index) =>
            segment.length === 1 ? (
              <circle key={`dot-${index}`} cx={segment[0].x} cy={segment[0].y} r={1.6} fill={color} />
            ) : null
          )}
          {layout.lastDot ? (
            <circle cx={layout.lastDot.x} cy={layout.lastDot.y} r={1.6} fill={color} />
          ) : null}
        </>
      ) : (
        <line
          x1={PAD_X}
          x2={width - PAD_X}
          y1={height / 2}
          y2={height / 2}
          stroke="var(--line-strong)"
          strokeWidth={1}
          strokeDasharray="2 2"
        />
      )}
    </svg>
  );
}
