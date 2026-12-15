/**
 * Capture tab: 2.4G / 5G capture configuration, save path, start/stop
 * controls and the live per-interface status table (desktop CapturePanel
 * parity, incl. double-click-to-stop).
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntdApp, Button, Checkbox, Input, Select, Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  ApiError,
  apiGetCaptureStatus,
  apiStartCapture,
  apiStopCapture,
  type CaptureBandConfig,
  type CaptureStatus,
} from '../api';
import { useAppContext } from '../app-context';
import { useI18n } from '../i18n';
import { on } from '../events';
import { formatSize } from '../format';
import Panel from './Panel';
import StatusChip from './StatusChip';
import DirPickerModal from './DirPickerModal';

const { Text } = Typography;

const CHANNELS_2G = Array.from({ length: 13 }, (_, i) => i + 1);
const CHANNELS_5G = [36, 40, 44, 48, 149, 153, 157, 161, 165];
const BANDWIDTHS = ['HT20', 'HT40+', '80MHz', '160MHz'];

export default function CaptureTab() {
  const { t } = useI18n();
  const { appState, connected } = useAppContext();
  const { message } = AntdApp.useApp();

  const [use2g, setUse2g] = useState(true);
  const [ch2g, setCh2g] = useState<number>(1);
  const [bw2g, setBw2g] = useState<string>('HT20');
  const [use5g, setUse5g] = useState(true);
  const [ch5g, setCh5g] = useState<number>(36);
  const [bw5g, setBw5g] = useState<string>('80MHz');
  const [saveDir, setSaveDir] = useState('');
  const [rows, setRows] = useState<CaptureStatus[]>([]);
  const [busy, setBusy] = useState(false);
  const [browseOpen, setBrowseOpen] = useState(false);

  const appliedRadiosRef = useRef('');

  const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

  const reload = useCallback(async () => {
    try {
      setRows(await apiGetCaptureStatus());
    } catch {
      /* keep the last view */
    }
  }, []);

  // Load + subscribe to per-interface stats.
  useEffect(() => {
    if (connected) void reload();
  }, [connected, reload]);

  useEffect(() => {
    const off = on('capture-stats', (event) => {
      setRows((prev) => {
        const idx = prev.findIndex((r) => r.iface === event.iface);
        const merged: CaptureStatus = {
          iface: event.iface,
          state: event.state,
          channel: event.channel ?? (idx >= 0 ? prev[idx].channel : 0),
          packets: event.packets,
          size_bytes: event.size_bytes,
          bandwidth: idx >= 0 ? prev[idx].bandwidth : undefined,
        };
        if (idx >= 0) {
          const next = [...prev];
          next[idx] = merged;
          return next;
        }
        return [...prev, merged];
      });
    });
    return off;
  }, []);

  // Pre-select channels from the device radio config (desktop set_radios parity).
  useEffect(() => {
    const radios = appState?.radios ?? [];
    const signature = JSON.stringify(radios.map((r) => [r.name, r.band, r.channel]));
    if (signature === appliedRadiosRef.current) return;
    appliedRadiosRef.current = signature;
    for (const r of radios) {
      if (r.band === '2g' && CHANNELS_2G.includes(r.channel)) setCh2g(r.channel);
      else if (r.band === '5g' && CHANNELS_5G.includes(r.channel)) setCh5g(r.channel);
    }
  }, [appState?.radios]);

  const capturing = rows.some((r) => r.state === 'capturing');

  const onStart = async () => {
    setBusy(true);
    try {
      const bands: { '2g'?: CaptureBandConfig; '5g'?: CaptureBandConfig } = {};
      if (use2g) bands['2g'] = { channel: ch2g, bandwidth: bw2g };
      if (use5g) bands['5g'] = { channel: ch5g, bandwidth: bw5g };
      await apiStartCapture(saveDir.trim(), bands);
      message.success(t('cap_started_ok'));
    } catch (e) {
      message.error(t('cap_start_failed', { error: errText(e) }));
    } finally {
      setBusy(false);
      void reload();
    }
  };

  const onStopAll = async () => {
    setBusy(true);
    try {
      await apiStopCapture({ all: true });
      message.success(t('cap_stopped_ok'));
    } catch (e) {
      message.error(t('cap_stop_failed', { error: errText(e) }));
    } finally {
      setBusy(false);
      void reload();
    }
  };

  const onStopIface = async (iface: string) => {
    try {
      await apiStopCapture({ iface });
      message.success(t('cap_stopped_ok'));
    } catch (e) {
      message.error(t('cap_stop_failed', { error: errText(e) }));
    } finally {
      void reload();
    }
  };

  const columns: ColumnsType<CaptureStatus> = [
    {
      title: t('cap_col_iface'),
      dataIndex: 'iface',
      key: 'iface',
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('cap_col_state'),
      dataIndex: 'state',
      key: 'state',
      width: 130,
      render: (value: CaptureStatus['state']) =>
        value === 'capturing' ? (
          <StatusChip tone="live" pulse>
            {t('cap_capturing')}
          </StatusChip>
        ) : (
          <StatusChip tone="neutral">{value === 'stopped' ? t('cap_stopped') : t('cap_idle')}</StatusChip>
        ),
    },
    {
      title: t('cap_col_channel'),
      dataIndex: 'channel',
      key: 'channel',
      width: 90,
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('cap_col_packets'),
      dataIndex: 'packets',
      key: 'packets',
      width: 110,
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('cap_col_size'),
      dataIndex: 'size_bytes',
      key: 'size_bytes',
      width: 110,
      render: (value: number) => formatSize(value),
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
  ];

  const defaultSaveDir = appState?.default_save_dir ?? 'captures';

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Panel title={t('cap_config')}>
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Space wrap>
            <Checkbox checked={use2g} disabled={capturing} onChange={(e) => setUse2g(e.target.checked)}>
              {t('cap_2g')}
            </Checkbox>
            <Text type="secondary">{t('cap_channel')}</Text>
            <Select
              style={{ width: 90 }}
              value={ch2g}
              disabled={capturing}
              onChange={setCh2g}
              options={CHANNELS_2G.map((ch) => ({ value: ch, label: String(ch) }))}
            />
            <Text type="secondary">{t('cap_bandwidth')}</Text>
            <Select
              style={{ width: 110 }}
              value={bw2g}
              disabled={capturing}
              onChange={setBw2g}
              options={BANDWIDTHS.map((bw) => ({ value: bw, label: bw }))}
            />
          </Space>
          <Space wrap>
            <Checkbox checked={use5g} disabled={capturing} onChange={(e) => setUse5g(e.target.checked)}>
              {t('cap_5g')}
            </Checkbox>
            <Text type="secondary">{t('cap_channel')}</Text>
            <Select
              style={{ width: 90 }}
              value={ch5g}
              disabled={capturing}
              onChange={setCh5g}
              options={CHANNELS_5G.map((ch) => ({ value: ch, label: String(ch) }))}
            />
            <Text type="secondary">{t('cap_bandwidth')}</Text>
            <Select
              style={{ width: 110 }}
              value={bw5g}
              disabled={capturing}
              onChange={setBw5g}
              options={BANDWIDTHS.map((bw) => ({ value: bw, label: bw }))}
            />
          </Space>
          <Space wrap style={{ width: '100%' }}>
            <Text type="secondary" style={{ whiteSpace: 'nowrap' }}>
              {t('cap_save_path')}
            </Text>
            <Input
              style={{ maxWidth: 480 }}
              value={saveDir}
              disabled={capturing}
              placeholder={t('cap_save_path_placeholder', { default_dir: defaultSaveDir })}
              onChange={(e) => setSaveDir(e.target.value)}
            />
            <Button disabled={capturing} onClick={() => setBrowseOpen(true)}>
              {t('cap_browse')}
            </Button>
            {appState?.default_save_dir ? (
              <Text type="secondary">{t('default_save_dir', { dir: appState.default_save_dir })}</Text>
            ) : null}
            {appState?.default_save_dir_resolved ? (
              <Text type="secondary">
                {t('resolved_save_dir', { dir: appState.default_save_dir_resolved })}
              </Text>
            ) : null}
          </Space>
          <DirPickerModal
            open={browseOpen}
            onSelect={(path) => {
              setSaveDir(path);
              setBrowseOpen(false);
            }}
            onCancel={() => setBrowseOpen(false)}
          />
          <Space wrap>
            <Button type="primary" loading={busy} disabled={!connected || capturing} onClick={() => void onStart()}>
              {t('cap_start')}
            </Button>
            <Button danger loading={busy} disabled={!connected || !capturing} onClick={() => void onStopAll()}>
              {t('cap_stop')}
            </Button>
            <Text type="secondary">{t('cap_stop_iface_hint')}</Text>
          </Space>
        </Space>
      </Panel>

      <Panel title={t('cap_status')}>
        <Table<CaptureStatus>
          size="small"
          rowKey="iface"
          columns={columns}
          dataSource={rows}
          pagination={false}
          onRow={(record) => ({
            onDoubleClick: () => {
              if (record.state === 'capturing') void onStopIface(record.iface);
            },
          })}
        />
      </Panel>
    </Space>
  );
}
