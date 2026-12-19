/**
 * Width helpers for the merged client tables (Task 10).
 *
 * AntD's `Table virtual` needs a numeric `scroll.x` and explicit column
 * widths. A fixed pixel value either scrolls sideways on wide windows or —
 * worse — lets the real `<table>` header stretch to `min-width: 100%` while
 * the virtualised (div-based) body rows stay at `scroll.x`, misaligning the
 * columns. So the table wrapper's width is observed and the columns are
 * scaled to fill exactly `scroll.x`.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

/** Width of the checkbox selection column (matches `rowSelection.columnWidth`). */
export const SELECTION_COL_WIDTH = 46;

/**
 * Split `total` px across columns by weight; widths are integers and sum to
 * exactly `total` (the remainder goes to the last column).
 */
export function fitColumnWidths(total: number, weights: number[]): number[] {
  const safeTotal = Math.max(weights.length * 48, Math.round(total));
  const out = weights.map((weight) => Math.floor(safeTotal * weight));
  const used = out.reduce((sum, width) => sum + width, 0);
  out[out.length - 1] += safeTotal - used;
  return out;
}

/**
 * Observe a wrapper element's inner width. Returns a stable callback ref and
 * a width that never drops below `minWidth` (below that the table scrolls
 * horizontally inside its wrapper, as usual). The wrapper is only rendered
 * once there are devices in scope, so the observer follows the node itself.
 */
export function useTableWidth(minWidth: number): [(node: HTMLDivElement | null) => void, number] {
  const [width, setWidth] = useState(() => Math.round(minWidth));
  const [node, setNode] = useState<HTMLDivElement | null>(null);
  const minRef = useRef(minWidth);
  minRef.current = minWidth;

  const setRef = useCallback((next: HTMLDivElement | null) => {
    setNode(next);
  }, []);

  useEffect(() => {
    if (!node) return;
    const measure = () => {
      const next = Math.max(Math.round(minRef.current), Math.round(node.clientWidth));
      setWidth((prev) => (prev === next ? prev : next));
    };
    measure();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', measure);
      return () => window.removeEventListener('resize', measure);
    }
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);

  return [setRef, width];
}
