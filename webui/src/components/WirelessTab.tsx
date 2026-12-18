/**
 * Virtual wireless clients tab: vertical stack — scan & associate
 * panel on top, virtual client list below, business simulation last.
 */

import { useCallback, useState } from 'react';
import type { VifStatus } from '../api';
import ClientTable from './ClientTable';
import ScanPanel from './ScanPanel';
import SimPanel from './SimPanel';

export default function WirelessTab() {
  // Selection and the full row list live here so SimPanel can run the
  // selected subset or all wireless clients.
  const [selected, setSelected] = useState<number[]>([]);
  const [allIndices, setAllIndices] = useState<number[]>([]);
  const onRowsChange = useCallback((rows: VifStatus[]) => {
    setAllIndices(rows.map((r) => r.index));
  }, []);

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr)',
        gap: 16,
        alignItems: 'start',
      }}
    >
      <ScanPanel />
      <ClientTable selected={selected} onSelectedChange={setSelected} onRowsChange={onRowsChange} />
      <SimPanel kind="wireless" selected={selected} allIndices={allIndices} />
    </div>
  );
}
