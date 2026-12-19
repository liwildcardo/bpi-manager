/**
 * LineChart — dependency-free SVG time-series chart (Task 12).
 *
 * One series or several, one shared time axis, optional second y axis (used by
 * the WAN latency/loss chart and the health breakdown so e.g. ms and % can be
 * read together). Null readings break the line instead of bridging a fake
 * segment; series are bucket-downsampled to `maxPoints` for display.
 *
 * A single-series convenience shape is accepted:
 *   <LineChart points={[{x, y}, …]} color="var(--cyan)" height={140} />
 * or the full form:
 *   <LineChart series={[{key, label, points, color, axis: 'left'|'right', area, dashed}]} />
 */

import { useMemo } from 'react';
import { formatLogTime } from '../../format';
import {
  areaPath,
  axisTicks,
  downsamplePoints,
  formatTick,
  linePath,
  niceDomain,
  segmentPixels,
  type ChartPoint,
} from './chart-utils';
import { useElementWidth } from './useElementWidth';

export type { ChartPoint };

export interface ChartSeries {
  key: string;
  /** Legend / accessible name for this series. */
  label: string;
  points: readonly ChartPoint[];
  /** Any CSS colour, typically a K1 token such as `var(--cyan)`. */
  color?: string;
  /** Which y axis the series is measured against (default `left`). */
  axis?: 'left' | 'right';
  /** Soft area fill under the line. */
  area?: boolean;
  dashed?: boolean;
  strokeWidth?: number;
}

export interface LineChartProps {
  /** Single-series convenience (ignored when `series` is supplied). */
  points?: readonly ChartPoint[];
  color?: string;
  /** Plot height in px (default 150). */
  height?: number;
  /** Max points per series after bucket downsampling (default 480). */
  maxPoints?: number;
  series?: readonly ChartSeries[];
  yFormat?: (value: number) => string;
  yRightFormat?: (value: number) => string;
  xFormat?: (value: number) => string;
  yMin?: number;
  yMax?: number;
  yRightMin?: number;
  yRightMax?: number;
  ariaLabel?: string;
  emptyText?: string;
  /** Defaults to true when there is more than one series. */
  legend?: boolean;
  className?: string;
}

const PAD_TOP = 10;
const PAD_BOTTOM = 21;
const PAD_LEFT = 46;
const PAD_RIGHT = 12;
const RIGHT_AXIS = 42;
const DEFAULT_MAX_POINTS = 480;
const Y_TICKS = 4;

export default function LineChart({
  points,
  color = 'var(--cyan)',
  height = 150,
  maxPoints = DEFAULT_MAX_POINTS,
  series,
  yFormat,
  yRightFormat,
  xFormat,
  yMin,
  yMax,
  yRightMin,
  yRightMax,
  ariaLabel,
  emptyText,
  legend,
  className,
}: LineChartProps): JSX.Element {
  const [setWidthRef, width] = useElementWidth(520);
  const plotHeight = Math.max(60, height);

  const all = useMemo<ChartSeries[]>(() => {
    const source: readonly ChartSeries[] =
      series && series.length > 0
        ? series
        : points
          ? [{ key: 'value', label: ariaLabel ?? '', points, color }]
          : [];
    const palette = ['var(--cyan)', 'var(--amber)', 'var(--green)', 'var(--red)'];
    return source.map((item, index) => ({
      ...item,
      color: item.color ?? palette[index % palette.length],
      axis: item.axis ?? 'left',
      points: downsamplePoints(item.points ?? [], maxPoints),
    }));
  }, [series, points, color, ariaLabel, maxPoints]);

  const hasRight = all.some((item) => item.axis === 'right');
  const plotLeft = PAD_LEFT;
  const plotRight = Math.max(PAD_LEFT + 40, width - (hasRight ? RIGHT_AXIS : PAD_RIGHT));
  const plotTop = PAD_TOP;
  const plotBottom = plotHeight - PAD_BOTTOM;
  const plotW = plotRight - plotLeft;
  const plotH = plotBottom - plotTop;

  const layout = useMemo(() => {
    let xMin = Infinity;
    let xMax = -Infinity;
    const leftValues: number[] = [];
    const rightValues: number[] = [];
    for (const item of all) {
      for (const point of item.points) {
        if (point.x < xMin) xMin = point.x;
        if (point.x > xMax) xMax = point.x;
        if (point.y !== null) (item.axis === 'right' ? rightValues : leftValues).push(point.y);
      }
    }
    if (!Number.isFinite(xMin) || !Number.isFinite(xMax)) {
      xMin = 0;
      xMax = 1;
    }
    if (xMax - xMin < 1e-6) {
      const pad = Math.max(1, Math.abs(xMin) * 0.01);
      xMin -= pad;
      xMax += pad;
    }
    const left = niceDomain(leftValues, Y_TICKS, yMin, yMax);
    const right = hasRight ? niceDomain(rightValues, Y_TICKS, yRightMin, yRightMax) : ([0, 1] as [number, number]);
    const xTickCount = Math.max(2, Math.min(5, Math.floor(plotW / 86)));
    const xTicks: number[] = [];
    for (let i = 0; i < xTickCount; i += 1) {
      xTicks.push(xMin + ((xMax - xMin) * i) / (xTickCount - 1));
    }
    // Ticks sit on multiples of a nice step (0/5/10/15/20), never on
    // span/4 fractions like 3.75 or 11.25 after a rounded upper bound.
    const leftTicks = axisTicks(left[0], left[1], Y_TICKS);
    const rightTicks = hasRight ? axisTicks(right[0], right[1], Y_TICKS) : [];
    const xOf = (x: number) => plotLeft + ((x - xMin) / (xMax - xMin)) * plotW;
    const yLeft = (y: number) => plotTop + (1 - (y - left[0]) / (left[1] - left[0])) * plotH;
    const yRight = (y: number) => plotTop + (1 - (y - right[0]) / (right[1] - right[0])) * plotH;
    const rendered = all.map((item) => {
      const yOf = item.axis === 'right' ? yRight : yLeft;
      const segments = segmentPixels(item.points, xOf, yOf);
      const lastSegment = segments.length > 0 ? segments[segments.length - 1] : null;
      return {
        ...item,
        segments,
        line: linePath(segments),
        area: item.area ? areaPath(segments, plotBottom) : '',
        lastDot: lastSegment && lastSegment.length > 1 ? lastSegment[lastSegment.length - 1] : null,
      };
    });
    return { xMin, xMax, xTicks, leftTicks, rightTicks, rendered, xOf, yLeft, yRight };
  }, [all, hasRight, plotLeft, plotTop, plotBottom, plotW, plotH, yMin, yMax, yRightMin, yRightMax]);

  const hasData = layout.rendered.some((item) => item.segments.length > 0);
  const showLegend = legend ?? all.length > 1;
  const leftFormat = yFormat ?? formatTick;
  const rightFormat = yRightFormat ?? yFormat ?? formatTick;
  const tickFormat = xFormat ?? formatLogTime;
  const pointCount = layout.rendered.reduce(
    (sum, item) => sum + item.points.filter((point) => point.y !== null).length,
    0
  );

  return (
    <div
      ref={setWidthRef}
      className={className ? `chart ${className}` : 'chart'}
      data-line-chart="1"
      data-chart-series={all.length}
      data-chart-points={pointCount}
      data-chart-empty={hasData ? undefined : '1'}
    >
      {showLegend ? (
        <div className="chart__legend">
          {all.map((item) => (
            <span key={item.key} className="chart__legend-item">
              <span
                className="chart__swatch"
                aria-hidden="true"
                style={{
                  background: item.dashed
                    ? `repeating-linear-gradient(90deg, ${item.color} 0 3px, transparent 3px 6px)`
                    : item.color,
                }}
              />
              {item.label}
            </span>
          ))}
        </div>
      ) : null}
      {hasData ? (
        <svg
          className="chart__svg"
          width={width}
          height={plotHeight}
          viewBox={`0 0 ${width} ${plotHeight}`}
          role="img"
          aria-label={ariaLabel}
        >
          {ariaLabel ? <title>{ariaLabel}</title> : null}
          {layout.leftTicks.map((value) => {
            const y = layout.yLeft(value);
            return (
              <g key={`left-${value}`}>
                <line x1={plotLeft} x2={plotRight} y1={y} y2={y} className="chart__grid" />
                <text x={plotLeft - 7} y={y + 3.2} textAnchor="end" className="chart__tick">
                  {leftFormat(value)}
                </text>
              </g>
            );
          })}
          {hasRight
            ? layout.rightTicks.map((value) => (
                <text
                  key={`right-${value}`}
                  x={plotRight + 7}
                  y={layout.yRight(value) + 3.2}
                  textAnchor="start"
                  className="chart__tick"
                >
                  {rightFormat(value)}
                </text>
              ))
            : null}
          {layout.xTicks.map((value, index) => {
            const x = layout.xOf(value);
            const anchor = index === 0 ? 'start' : index === layout.xTicks.length - 1 ? 'end' : 'middle';
            return (
              <g key={`x-${index}`}>
                <line
                  x1={x}
                  x2={x}
                  y1={plotBottom}
                  y2={plotBottom + 4}
                  className="chart__grid"
                />
                <text x={x} y={plotBottom + 16} textAnchor={anchor} className="chart__tick">
                  {tickFormat(value)}
                </text>
              </g>
            );
          })}
          {layout.rendered.map((item) => (
            <g key={item.key} data-chart-key={item.key}>
              {item.area ? <path d={item.area} fill={item.color} fillOpacity={0.12} stroke="none" /> : null}
              {item.line ? (
                <path
                  d={item.line}
                  fill="none"
                  stroke={item.color}
                  strokeWidth={item.strokeWidth ?? 1.6}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeDasharray={item.dashed ? '4 3' : undefined}
                />
              ) : null}
              {item.segments.map((segment, index) =>
                segment.length === 1 ? (
                  <circle
                    key={`singleton-${index}`}
                    cx={segment[0].x}
                    cy={segment[0].y}
                    r={2}
                    fill={item.color}
                  />
                ) : null
              )}
              {item.lastDot ? (
                <circle
                  cx={item.lastDot.x}
                  cy={item.lastDot.y}
                  r={2.2}
                  fill={item.color}
                  data-chart-last={item.key}
                />
              ) : null}
            </g>
          ))}
        </svg>
      ) : (
        <div className="chart__empty" style={{ height: plotHeight }} role="status" data-chart-empty-box="1">
          {emptyText ?? '—'}
        </div>
      )}
    </div>
  );
}
