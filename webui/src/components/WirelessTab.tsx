/**
 * Virtual wireless clients tab: vertical stack — scan & associate
 * panel on top, virtual client list below.
 */

import ClientTable from './ClientTable';
import ScanPanel from './ScanPanel';

export default function WirelessTab() {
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
      <ClientTable />
    </div>
  );
}
