/**
 * Instrument panel: title bar (title left, optional meta/actions right)
 * over a hairline rule, body below. Replaces antd Card across all tabs.
 */

import type { ReactNode } from 'react';

export interface PanelProps {
  title: ReactNode;
  meta?: ReactNode;
  children: ReactNode;
}

export default function Panel({ title, meta, children }: PanelProps) {
  return (
    <section className="panel">
      <header className="panel__head">
        <h2 className="panel__title">{title}</h2>
        {meta ? <div className="panel__meta">{meta}</div> : null}
      </header>
      <div className="panel__body">{children}</div>
    </section>
  );
}
