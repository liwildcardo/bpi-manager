/**
 * Bottom of the wireless tab: virtual client status table with
 * selection, delete / reconnect / delete-all / refresh controls and a
 * polling-interval setting.
 */

import { useCallback, useEffect, useState } from 'react';
import { App as AntdApp, Button, InputNumber, Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ApiError, apiDeleteVifs, apiGetVifStatus, apiRefreshVifs, apiReconnectVifs, apiSetPollInterval, type VifStatus } from '../api';
import { useAppContext } from '../app-context';
import { useI18n } from '../i18n';
import { on } from '../events';
import { bandLabel } from '../format';
import { downloadCsv, fileStamp, toCsv } from '../exportCsv';
import Panel from './Panel';
import StatusChip from './StatusChip';

const { Text } = Typography;

/** VIF state → chip tone (spec §7 mapping: online→ok, offline→warn, disconnect→bad). */
const STATE_TONE: Record<string, 'ok' | 'warn' | 'bad'> = {
  online: 'ok',
  offline: 'warn',
  disconnect: 'bad',
};

export default function ClientTable({
  selected,
  onSelectedChange,
  onRowsChange,
}: {
  selected: number[];
  onSelectedChange: (v: number[]) => void;
  onRowsChange: (rows: VifStatus[]) => void;
}) {
  const { t } = useI18n();
  const { appState, connected, refreshState } = useAppContext();
  const { message } = AntdApp.useApp();

  const [rows, setRows] = useState<VifStatus[]>([]);
  const [busyOp, setBusyOp] = useState<'delete' | 'deleteAll' | 'reconnect' | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [intervalSec, setIntervalSec] = useState<number>(10);

  const locks = appState?.locks;
  const locked = Boolean(locks?.vif || locks?.lan_ip) || !connected;

  const reload = useCallback(async () => {
    try {
      setRows(await apiGetVifStatus());
    } catch {
      /* keep the last view */
    }
    void refreshState();
  }, [refreshState]);

  // Initial load + SSE push refresh.
  useEffect(() => {
    if (connected) void reload();
  }, [connected, reload]);

  useEffect(() => {
    const off = on('vifs', (event) => setRows(event.items));
    return off;
  }, []);

  // Keep the polling input in sync with the server-side interval.
  useEffect(() => {
    const v = appState?.poll?.vif_interval;
    if (typeof v === 'number' && v > 0) setIntervalSec(v);
  }, [appState?.poll?.vif_interval]);

  // Selection is keyed by VIF index and survives refreshes: drop indices whose
  // row vanished. `rows` is the only trigger on purpose — depending on
  // `selected` would notify the parent on every selection change and loop.
  useEffect(() => {
    const pruned = selected.filter((idx) => rows.some((r) => r.index === idx));
    if (pruned.length !== selected.length) onSelectedChange(pruned);
  }, [rows]);

  // Publish the row list upward so WirelessTab can hand SimPanel the full
  // index set for "run all". The callback is deliberately not a dependency:
  // an unstable parent callback would re-notify on every parent render.
  useEffect(() => {
    onRowsChange(rows);
  }, [rows]);

  const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

  const onDeleteSelected = async () => {
    setBusyOp('delete');
    try {
      await apiDeleteVifs({ indices: selected });
      message.success(t('vifs_deleted', { indices: selected.join(', ') }));
      onSelectedChange([]);
    } catch (e) {
      message.error(t('delete_vif_failed', { error: errText(e) }));
    } finally {
      setBusyOp(null);
      void reload();
    }
  };

  const onDeleteAll = async () => {
    setBusyOp('deleteAll');
    try {
      await apiDeleteVifs({ all: true });
      message.success(t('all_vifs_deleted'));
      onSelectedChange([]);
    } catch (e) {
      message.error(t('delete_vif_failed', { error: errText(e) }));
    } finally {
      setBusyOp(null);
      void reload();
    }
  };

  const onReconnect = async () => {
    setBusyOp('reconnect');
    try {
      await apiReconnectVifs(selected);
      message.success(t('vifs_reconnect_done'));
    } catch (e) {
      message.error(t('delete_vif_failed', { error: errText(e) }));
    } finally {
      setBusyOp(null);
      void reload();
    }
  };

  const onRefresh = async () => {
    setRefreshing(true);
    try {
      const data = await apiRefreshVifs();
      const total = Object.values(data.vif_indices ?? {}).reduce((sum, list) => sum + list.length, 0);
      message.success(t('clients_refreshed', { count: total }));
    } catch (e) {
      message.error(t('delete_vif_failed', { error: errText(e) }));
    } finally {
      setRefreshing(false);
      void reload();
    }
  };

  const onIntervalChange = (value: number | null) => {
    if (typeof value !== 'number' || value < 2 || value > 300) return;
    setIntervalSec(value);
    apiSetPollInterval('vif', value).catch(() => {
      /* best effort – the next push keeps the table alive */
    });
  };

  const onExport = () => {
    const statusLabel = (s: VifStatus['state']) =>
      s === 'online' ? t('status_online') : s === 'offline' ? t('status_offline') : t('status_disconnect');
    const csv = toCsv(
      [t('client_mac'), t('client_band'), t('client_ip'), t('client_status')],
      rows.map((r) => [r.macaddr, bandLabel(r.band), r.ip_address ?? '', statusLabel(r.state)]),
    );
    downloadCsv(`vif-clients-${fileStamp()}.csv`, csv);
  };

  const columns: ColumnsType<VifStatus> = [
    {
      title: t('client_mac'),
      dataIndex: 'macaddr',
      key: 'macaddr',
      render: (value: string) => <Text copyable={{ text: value }}>{value}</Text>,
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('client_band'),
      dataIndex: 'band',
      key: 'band',
      width: 100,
      render: (value: string) => bandLabel(value),
    },
    {
      title: t('client_ip'),
      dataIndex: 'ip_address',
      key: 'ip_address',
      render: (value: string) => value || '—',
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('client_status'),
      dataIndex: 'state',
      key: 'state',
      width: 110,
      render: (value: VifStatus['state']) => (
        <StatusChip tone={STATE_TONE[value] ?? 'neutral'}>
          {value === 'online'
            ? t('status_online')
            : value === 'offline'
              ? t('status_offline')
              : t('status_disconnect')}
        </StatusChip>
      ),
    },
  ];

  return (
    <Panel title={t('virtual_clients')}>
      <Table<VifStatus>
        size="small"
        rowKey="index"
        columns={columns}
        dataSource={rows}
        pagination={false}
        scroll={{ x: true, y: 360 }}
        locale={{ emptyText: t('empty_clients') }}
        rowSelection={{
          selectedRowKeys: selected,
          onChange: (keys) => onSelectedChange(keys as number[]),
          preserveSelectedRowKeys: true,
        }}
      />
      <Space wrap style={{ marginTop: 12 }}>
        <Button danger loading={busyOp === 'delete'} disabled={locked || selected.length === 0} onClick={() => void onDeleteSelected()}>
          {t('delete_selected')}
        </Button>
        <Button loading={busyOp === 'reconnect'} disabled={locked || selected.length === 0} onClick={() => void onReconnect()}>
          {t('reconnect')}
        </Button>
        <Button danger loading={busyOp === 'deleteAll'} disabled={locked || rows.length === 0} onClick={() => void onDeleteAll()}>
          {t('delete_all')}
        </Button>
        <Button loading={refreshing} disabled={!connected || Boolean(locks?.lan_ip)} onClick={() => void onRefresh()}>
          {t('refresh')}
        </Button>
        <Button disabled={rows.length === 0} onClick={onExport}>
          {t('client_export')}
        </Button>
        <Text type="secondary">{t('refresh_interval')}</Text>
        <InputNumber
          min={2}
          max={300}
          step={1}
          value={intervalSec}
          suffix="s"
          onChange={onIntervalChange}
          disabled={!connected}
        />
      </Space>
    </Panel>
  );
}
