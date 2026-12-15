/**
 * Virtual wired clients tab: create form (count + optional VLAN),
 * multi-select status table and delete / refresh / polling controls
 * (mirrors the desktop WiredPanel).
 */

import { useCallback, useEffect, useState } from 'react';
import { App as AntdApp, Button, Input, InputNumber, Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  ApiError,
  apiCreateWired,
  apiDeleteWired,
  apiGetWiredStatus,
  apiRefreshWired,
  apiSetPollInterval,
  type WiredClientStatus,
} from '../api';
import { useAppContext } from '../app-context';
import { useI18n } from '../i18n';
import { on } from '../events';
import { downloadCsv, fileStamp, toCsv } from '../exportCsv';
import Panel from './Panel';
import StatusChip, { type ChipTone } from './StatusChip';
import SimPanel from './SimPanel';

const { Text } = Typography;

/** Client state → chip tone (spec §7 mapping: online→ok, offline→warn, disconnect→bad). */
const STATE_TONE: Record<string, ChipTone> = {
  online: 'ok',
  offline: 'warn',
  disconnect: 'bad',
};

export default function WiredTab() {
  const { t } = useI18n();
  const { appState, connected, refreshState } = useAppContext();
  const { message } = AntdApp.useApp();

  const [rows, setRows] = useState<WiredClientStatus[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [count, setCount] = useState(1);
  const [vlan, setVlan] = useState('');
  const [busyOp, setBusyOp] = useState<'create' | 'delete' | 'deleteAll' | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [intervalSec, setIntervalSec] = useState<number>(10);

  const locks = appState?.locks;
  const locked = Boolean(locks?.wired || locks?.lan_ip) || !connected;

  const reload = useCallback(async () => {
    try {
      setRows(await apiGetWiredStatus());
    } catch {
      /* keep the current view (desktop degradation parity) */
    }
    void refreshState();
  }, [refreshState]);

  useEffect(() => {
    if (connected) void reload();
  }, [connected, reload]);

  useEffect(() => {
    const off = on('wired', (event) => setRows(event.items));
    return off;
  }, []);

  useEffect(() => {
    const v = appState?.poll?.wired_interval;
    if (typeof v === 'number' && v > 0) setIntervalSec(v);
  }, [appState?.poll?.wired_interval]);

  useEffect(() => {
    setSelected((prev) => prev.filter((idx) => rows.some((r) => r.index === idx)));
  }, [rows]);

  const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

  const onCreate = async () => {
    // VLAN validation (desktop parity): 1-4094 or empty.
    let vlanId: number | undefined;
    const raw = vlan.trim();
    if (raw) {
      const n = Number(raw);
      if (!Number.isInteger(n) || n < 1 || n > 4094) {
        message.warning(t('wired_vlan_invalid'));
        return;
      }
      vlanId = n;
    }
    setBusyOp('create');
    try {
      const job = await apiCreateWired(count, vlanId);
      const res = job.result as { ok?: number; total?: number } | undefined;
      const ok = typeof res?.ok === 'number' ? res.ok : count;
      const total = typeof res?.total === 'number' ? res.total : count;
      message.success(t('wired_created_done', { ok, total }));
    } catch (e) {
      message.error(t('wired_create_failed', { error: errText(e) }));
    } finally {
      setBusyOp(null);
      void reload();
    }
  };

  const onDeleteSelected = async () => {
    setBusyOp('delete');
    try {
      await apiDeleteWired({ indices: selected });
      message.success(t('wired_deleted'));
      setSelected([]);
    } catch (e) {
      message.error(t('wired_delete_failed', { error: errText(e) }));
    } finally {
      setBusyOp(null);
      void reload();
    }
  };

  const onDeleteAll = async () => {
    setBusyOp('deleteAll');
    try {
      await apiDeleteWired({ all: true });
      message.success(t('wired_deleted'));
      setSelected([]);
    } catch (e) {
      message.error(t('wired_delete_failed', { error: errText(e) }));
    } finally {
      setBusyOp(null);
      void reload();
    }
  };

  const onRefresh = async () => {
    setRefreshing(true);
    try {
      const data = await apiRefreshWired();
      setRows(data);
      message.success(t('wired_refreshed', { count: data.length }));
    } catch {
      message.warning(t('wired_probe_failed'));
    } finally {
      setRefreshing(false);
      void refreshState();
    }
  };

  const onIntervalChange = (value: number | null) => {
    if (typeof value !== 'number' || value < 2 || value > 300) return;
    setIntervalSec(value);
    apiSetPollInterval('wired', value).catch(() => {
      /* best effort */
    });
  };

  const onExport = () => {
    const statusLabel = (s: WiredClientStatus['state']) =>
      s === 'online' ? t('status_online') : s === 'offline' ? t('status_offline') : t('status_disconnect');
    const csv = toCsv(
      [t('client_mac'), t('wired_vlan_col'), t('client_ip'), t('client_status')],
      rows.map((r) => [r.macaddr, r.vlan_id ?? '', r.ip_address ?? '', statusLabel(r.state)]),
    );
    downloadCsv(`wired-clients-${fileStamp()}.csv`, csv);
  };

  const columns: ColumnsType<WiredClientStatus> = [
    {
      title: t('client_mac'),
      dataIndex: 'macaddr',
      key: 'macaddr',
      render: (value: string) => <Text copyable={{ text: value }}>{value}</Text>,
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('wired_vlan_col'),
      dataIndex: 'vlan_id',
      key: 'vlan_id',
      width: 90,
      render: (value: number | null) => value ?? '—',
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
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
      render: (value: WiredClientStatus['state']) => (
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
    <div style={{ display: 'grid', gap: 16, alignItems: 'start' }}>
      <Panel title={t('wired_group')}>
      <Space wrap style={{ marginBottom: 12 }}>
        <Text type="secondary">{t('wired_count')}</Text>
        <InputNumber min={1} max={999} step={1} value={count} onChange={(value) => setCount(value ?? 1)} disabled={locked} />
        <Text type="secondary">{t('wired_vlan')}</Text>
        <Input
          style={{ width: 200 }}
          placeholder={t('wired_vlan_placeholder')}
          value={vlan}
          onChange={(e) => setVlan(e.target.value)}
          disabled={locked}
        />
        <Button type="primary" loading={busyOp === 'create'} disabled={locked} onClick={() => void onCreate()}>
          {t('wired_create_btn')}
        </Button>
      </Space>

      <Table<WiredClientStatus>
        size="small"
        rowKey="index"
        columns={columns}
        dataSource={rows}
        pagination={false}
        scroll={{ x: true, y: 360 }}
        locale={{ emptyText: t('wired_no_clients') }}
        rowSelection={{
          selectedRowKeys: selected,
          onChange: (keys) => setSelected(keys as number[]),
          preserveSelectedRowKeys: true,
        }}
      />

      <Space wrap style={{ marginTop: 12 }}>
        <Button danger loading={busyOp === 'delete'} disabled={locked || selected.length === 0} onClick={() => void onDeleteSelected()}>
          {t('delete_selected')}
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
      <SimPanel selected={selected} allIndices={rows.map((r) => r.index)} />
    </div>
  );
}
