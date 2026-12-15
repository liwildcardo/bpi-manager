/**
 * Status chip: a colored dot plus its label, in one of the five tones.
 * The color never stands alone — the text always says the state.
 */

import type { ReactNode } from 'react';

export type ChipTone = 'ok' | 'warn' | 'bad' | 'live' | 'neutral';

export interface StatusChipProps {
  tone: ChipTone;
  /** Breathe the dot — used for running/recording states only. */
  pulse?: boolean;
  children: ReactNode;
}

export default function StatusChip({ tone, pulse = false, children }: StatusChipProps) {
  return (
    <span className={`chip chip--${tone}`}>
      <i className={pulse ? 'chip__dot chip__dot--pulse' : 'chip__dot'} aria-hidden="true" />
      {children}
    </span>
  );
}
