/**
 * Top of the wireless tab: radio selection + scan, sortable AP
 * table with single-row selection, and the association form that creates
 * virtual wireless clients (mirrors the desktop ScanPanel).
 */

import { useEffect, useMemo, useState } from 'react';
import { App as AntdApp, Button, Input, InputNumber, Select, Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ApiError, apiCreateVifs, apiScan, type ApInfo } from '../api';
import { useAppContext } from '../app-context';
import { useI18n } from '../i18n';
import { on } from '../events';
import Panel from './Panel';

const { Text } = Typography;

/** Encryption options exactly as in the desktop ScanPanel (label → UCI value). */
const ENCRYPTION_OPTIONS = [
  { label: 'Open', value: 'none' },
  { label: 'WEP', value: 'wep' },
  { label: 'WPA-PSK', value: 'psk' },
  { label: 'WPA2-PSK', value: 'psk2' },
  { label: 'WPA/WPA2-PSK', value: 'psk-mixed' },
  { label: 'WPA3-SAE', value: 'sae' },
  { label: 'WPA2/WPA3-SAE', value: 'sae-mixed' },
];

export default function ScanPanel() {
  const { t } = useI18n();
  const { appState, connected, refreshState } = useAppContext();
  const { message, modal } = AntdApp.useApp();

  const [radioName, setRadioName] = useState<string | undefined>(undefined);
  const [aps, setAps] = useState<ApInfo[]>([]);
  const [selectedAp, setSelectedAp] = useState<ApInfo | null>(null);
  const [encryption, setEncryption] = useState<string>('none');
  const [key, setKey] = useState('');
  const [count, setCount] = useState(1);
  const [scanning, setScanning] = useState(false);
  const [creating, setCreating] = useState(false);

  const radios = appState?.radios ?? [];
  const maxStas = appState?.max_stas ?? 19;
  const locks = appState?.locks;
  const locked = Boolean(locks?.vif || locks?.lan_ip) || !connected;

  // Keep a valid radio selected.
  useEffect(() => {
    if (radios.length === 0) {
      setRadioName(undefined);
      return;
    }
    setRadioName((prev) => (prev && radios.some((r) => r.name === prev) ? prev : radios[0].name));
  }, [radios]);

  // SSE scan push (e.g. results arriving after reconnect).
  useEffect(() => {
    const off = on('scan', (event) => {
      if (event.radio === radioName) {
        setAps(event.aps);
        setSelectedAp(null);
      }
    });
    return off;
  }, [radioName]);

  const vifCountForRadio = useMemo(
    () => (radioName ? (appState?.vif_indices?.[radioName] ?? []).length : 0),
    [appState?.vif_indices, radioName]
  );

  const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

  const onScan = async () => {
    if (!radioName) return;
    // Hardware-limit guard before scanning (desktop parity).
    if (vifCountForRadio >= maxStas) {
      modal.warning({
        title: t('scan_unavailable'),
        content: t('scan_blocked_max_vifs', { max: maxStas }),
      });
      return;
    }
    setScanning(true);
    try {
      const job = await apiScan(radioName);
      // Contract: result is ApInfo[]. Tolerate a legacy {aps:[...]} wrapper too.
      const raw = job.result as ApInfo[] | { aps?: ApInfo[] } | null | undefined;
      const result: ApInfo[] = Array.isArray(raw) ? raw : Array.isArray(raw?.aps) ? raw.aps : [];
      setAps(result);
      setSelectedAp(null);
    } catch (e) {
      message.error(t('scan_failed', { error: errText(e) }));
    } finally {
      setScanning(false);
    }
  };

  const onCreate = async () => {
    if (!selectedAp || !radioName) return;
    // Batch limit check (desktop parity).
    if (vifCountForRadio + count > maxStas) {
      message.error(t('max_vifs_reached', { requested: count, max: maxStas, existing: vifCountForRadio }), 8);
      return;
    }
    setCreating(true);
    try {
      await apiCreateVifs({
        radio_name: radioName,
        ssid: selectedAp.ssid,
        bssid: selectedAp.bssid,
        encryption,
        key,
        count,
      });
      message.success(t('batch_completed'));
    } catch (e) {
      message.error(t('create_vif_failed', { error: errText(e) }));
    } finally {
      setCreating(false);
      void refreshState();
    }
  };

  const columns: ColumnsType<ApInfo> = [
    {
      title: t('table_header_ssid'),
      dataIndex: 'ssid',
      key: 'ssid',
      sorter: (a, b) => a.ssid.localeCompare(b.ssid),
    },
    {
      title: t('table_header_bssid'),
      dataIndex: 'bssid',
      key: 'bssid',
      sorter: (a, b) => a.bssid.localeCompare(b.bssid),
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('table_header_ch'),
      dataIndex: 'channel',
      key: 'channel',
      width: 80,
      sorter: (a, b) => a.channel - b.channel,
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('table_header_signal'),
      dataIndex: 'signal',
      key: 'signal',
      width: 90,
      sorter: (a, b) => a.signal - b.signal,
      onCell: () => ({ className: 'mono' }),
      onHeaderCell: () => ({ className: 'mono' }),
    },
    {
      title: t('table_header_encryption'),
      dataIndex: 'encryption',
      key: 'encryption',
      sorter: (a, b) => a.encryption.localeCompare(b.encryption),
    },
  ];

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Panel
        title={t('scan')}
        meta={
          <Text type="secondary">
            {t('count_label')} {vifCountForRadio}/{maxStas}
          </Text>
        }
      >
        <Space wrap style={{ marginBottom: 12 }}>
          <Text type="secondary">{t('radio')}</Text>
          <Select
            style={{ minWidth: 220 }}
            value={radioName}
            options={radios.map((r) => ({ value: r.name, label: r.display_name }))}
            onChange={(value) => {
              setRadioName(value);
              setAps([]);
              setSelectedAp(null);
            }}
            disabled={locked || radios.length === 0}
          />
          <Button type="primary" loading={scanning} disabled={locked || !radioName} onClick={() => void onScan()}>
            {t('scan')}
          </Button>
        </Space>
        <Table<ApInfo>
          size="small"
          rowKey="bssid"
          columns={columns}
          dataSource={aps}
          pagination={false}
          scroll={{ x: true, y: 300 }}
          locale={{ emptyText: t('empty_scan') }}
          rowSelection={{
            type: 'radio',
            selectedRowKeys: selectedAp ? [selectedAp.bssid] : [],
            onSelect: (record) => {
              setSelectedAp(record);
              // Auto-match the encryption mode of the selected AP (desktop parity).
              if (record.uci_encryption && ENCRYPTION_OPTIONS.some((o) => o.value === record.uci_encryption)) {
                setEncryption(record.uci_encryption);
              }
            },
            hideSelectAll: true,
          }}
          onRow={(record) => ({
            onClick: () => {
              setSelectedAp(record);
              if (record.uci_encryption && ENCRYPTION_OPTIONS.some((o) => o.value === record.uci_encryption)) {
                setEncryption(record.uci_encryption);
              }
            },
          })}
        />
      </Panel>

      <Panel title={t('associate')}>
        <Space wrap size={12}>
          <Text type="secondary">{t('encryption_label')}</Text>
          <Select
            style={{ width: 170 }}
            value={encryption}
            options={ENCRYPTION_OPTIONS}
            onChange={setEncryption}
            disabled={locked}
          />
          <Text type="secondary">{t('password_label')}</Text>
          <Input.Password
            style={{ width: 180 }}
            value={key}
            onChange={(e) => setKey(e.target.value)}
            disabled={locked}
          />
          <Text type="secondary">{t('count_label')}</Text>
          <InputNumber
            min={1}
            max={maxStas}
            step={1}
            value={count}
            onChange={(value) => setCount(value ?? 1)}
            disabled={locked}
          />
          <Button
            type="primary"
            loading={creating}
            disabled={locked || !selectedAp}
            onClick={() => void onCreate()}
          >
            {t('create_vif_btn')}
          </Button>
        </Space>
        {selectedAp ? (
          <div style={{ marginTop: 8 }}>
            <Text type="secondary">
              {t('table_header_ssid')}: {selectedAp.ssid} ({selectedAp.bssid})
            </Text>
          </div>
        ) : null}
      </Panel>
    </Space>
  );
}
