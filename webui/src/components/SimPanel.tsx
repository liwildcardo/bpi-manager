/**
 * Business simulation card (virtual wired and wireless clients): rate-limited
 * large-file download. Each client downloads one file to /dev/null on the BPi;
 * finishing the file marks it success. Selected clients run in parallel up to
 * the server's concurrency cap, the rest queue and fill free slots. Mounted
 * once per client type; `kind` scopes API calls, SSE events and lock checks,
 * so the two instances keep fully independent state.
 */
import {
  App as AntdApp,
  Button,
  Input,
  InputNumber,
  Select,
  Space,
  Table,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  apiDeleteSimulationRow,
  apiGetSimulationStatus,
  apiStartSimulation,
  apiStopSimulation,
  type SimClientType,
  type SimRow,
  type SimState,
} from '../api';
import { useAppContext } from '../app-context';
import { on } from '../events';
import { useI18n } from '../i18n';
import { downloadPresets } from '../data/downloadPresets';
import Panel from './Panel';
import StatusChip, { type ChipTone } from './StatusChip';

const { Text } = Typography;

const DEFAULT_URL =
  'https://mirrors.aliyun.com/alpine/v3.20/releases/x86_64/netboot-3.20.10/modloop-lts';

/** Sim state → chip tone; `running` breathes (the "in flight" indicator). */
const SIM_TONE: Record<SimState, ChipTone> = {
  queued: 'neutral',
  running: 'live',
  success: 'ok',
  failed: 'bad',
  stopped: 'warn',
};

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function formatSpeed(bps: number): string {
  if (bps >= 1024 * 1024) return `${(bps / 1024 / 1024).toFixed(2)} MB/s`;
  return `${(bps / 1024).toFixed(1)} KB/s`;
}

export default function SimPanel({
  kind,
  selected,
  allIndices,
}: {
  kind: SimClientType;
  selected: number[];
  allIndices: number[];
}) {
  const { t } = useI18n();
  const { message } = AntdApp.useApp();
  const { appState, connected } = useAppContext();
  const locks = appState?.locks;
  const kindLock = kind === 'wired' ? locks?.wired : locks?.vif;
  const locked = Boolean(kindLock || locks?.lan_ip) || !connected;

  const [url, setUrl] = useState(DEFAULT_URL);
  const [rate, setRate] = useState<number>(1);
  const [running, setRunning] = useState(false);
  const [rows, setRows] = useState<SimRow[]>([]);
  const [busy, setBusy] = useState<'start' | 'stop' | null>(null);

  useEffect(() => {
    void apiGetSimulationStatus(kind)
      .then((s) => {
        setRunning(s.running);
        setRows(s.rows);
      })
      .catch(() => undefined);
    return on('sim-progress', (ev) => {
      if (ev.client_type !== kind) return;
      setRunning(ev.running);
      setRows(ev.rows);
    });
  }, [kind]);

  const start = useCallback(
    async (indices: number[] | 'all') => {
      setBusy('start');
      try {
        const r = await apiStartSimulation({ type: 'download', url, rate_limit_mbps: rate, indices, client_type: kind });
        if (r.started + r.queued > 0) setRunning(true);
      } catch (e) {
        message.error(e instanceof ApiError ? e.message : String(e), 6);
      } finally {
        setBusy(null);
      }
    },
    [kind, message, rate, url]
  );

  const stop = useCallback(async () => {
    setBusy('stop');
    try {
      await apiStopSimulation(kind);
      setRunning(false);
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : String(e), 6);
    } finally {
      setBusy(null);
    }
  }, [kind, message]);

  const deleteRow = useCallback(
    async (index: number) => {
      try {
        const r = await apiDeleteSimulationRow(index, kind);
        if (!r.deleted) message.warning(t('sim_delete_row_failed'));
      } catch (e) {
        message.error(e instanceof ApiError ? e.message : String(e), 6);
      }
    },
    [kind, message, t]
  );

  const columns: ColumnsType<SimRow> = [
    { title: t('client_mac'), dataIndex: 'mac', key: 'mac', onCell: () => ({ className: 'mono' }), onHeaderCell: () => ({ className: 'mono' }) },
    { title: t('client_ip'), dataIndex: 'ip', key: 'ip', onCell: () => ({ className: 'mono' }), onHeaderCell: () => ({ className: 'mono' }) },
    {
      title: t('client_status'),
      key: 'state',
      render: (_, row) => (
        <StatusChip tone={SIM_TONE[row.state]} pulse={row.state === 'running'}>
          {t(`sim_status_${row.state}`)}
        </StatusChip>
      ),
    },
    {
      title: t('sim_col_traffic'),
      key: 'bytes',
      render: (_, row) => formatSize(row.bytes),
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('sim_col_speed'),
      key: 'speed',
      render: (_, row) => formatSpeed(row.speed_bps),
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: '',
      key: 'action',
      width: 80,
      render: (_, row) => (
        <Button
          type="link"
          danger
          size="small"
          disabled={row.state === 'running' || row.state === 'queued'}
          onClick={() => void deleteRow(row.index)}
        >
          {t('sim_delete_row')}
        </Button>
      ),
    },
  ];

  return (
    <Panel title={t('sim_title')}>
      <Space wrap style={{ marginBottom: 12 }}>
        <Text type="secondary">{t('sim_type')}</Text>
        <Select
          style={{ width: 180 }}
          value="download"
          options={[{ value: 'download', label: t('sim_type_download') }]}
          disabled={locked || running}
        />
        <Text type="secondary">{t('sim_preset')}</Text>
        <Select
          style={{ maxWidth: 460 }}
          showSearch
          placeholder={t('sim_preset_placeholder')}
          optionFilterProp="label"
          value={null}
          onChange={(v) => {
            if (v) setUrl(v);
          }}
          options={downloadPresets.map((p) => ({
            value: p.url,
            label: `${p.site} · ${p.name} · ${formatSize(p.bytes)}`,
          }))}
          disabled={locked || running}
        />
        <Text type="secondary">{t('sim_url')}</Text>
        <Input
          style={{ maxWidth: 420, minWidth: 240 }}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          disabled={locked || running}
        />
        <Text type="secondary">{t('sim_rate_limit')}</Text>
        <InputNumber
          min={0.1}
          step={0.5}
          value={rate}
          onChange={(v) => setRate(v ?? 1)}
          disabled={locked || running}
        />
      </Space>
      <Space wrap style={{ marginBottom: 12 }}>
        <Button
          type="primary"
          loading={busy === 'start'}
          disabled={locked || running || selected.length === 0}
          onClick={() => void start(selected)}
        >
          {t('sim_start_selected')}
        </Button>
        <Button
          loading={busy === 'start'}
          disabled={locked || running || allIndices.length === 0}
          onClick={() => void start('all')}
        >
          {t('sim_start_all')}
        </Button>
        <Button danger loading={busy === 'stop'} disabled={!running} onClick={() => void stop()}>
          {t('sim_stop')}
        </Button>
      </Space>
      <Table rowKey="index" size="small" columns={columns} dataSource={rows} pagination={false} />
    </Panel>
  );
}
