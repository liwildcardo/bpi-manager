/**
 * Observe an element's pixel width so the pure-SVG charts can draw at real
 * pixels (crisp 1px gridlines and un-stretched tick labels) instead of
 * stretching a fixed `viewBox` with `preserveAspectRatio="none"`.
 */

import { useCallback, useEffect, useState } from 'react';

export function useElementWidth(fallback = 520): [(node: HTMLDivElement | null) => void, number] {
  const [width, setWidth] = useState(fallback);
  const [node, setNode] = useState<HTMLDivElement | null>(null);

  const setRef = useCallback((next: HTMLDivElement | null) => {
    setNode(next);
  }, []);

  useEffect(() => {
    if (!node) return;
    const measure = () => {
      const measured = Math.round(node.getBoundingClientRect().width || node.clientWidth || fallback);
      const next = Math.max(120, measured);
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
  }, [node, fallback]);

  return [setRef, width];
}
