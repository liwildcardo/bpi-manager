/**
 * "Simulate selected clients" dialog shared by the Wireless and Wired pages.
 *
 * The fleet simulation page always targets `indices: 'all'`, but the legacy
 * single-device SimPanel also offered 开始所选. This small dialog restores that
 * capability: the selected client indices (grouped per device by
 * `useScopedStatus`) are started with one per-device `apiStartSimulation` call
 * through `runAcross`, so only the selected clients download. URL and rate
 * default to the last fleet-simulation config or the first verified download
 * preset (1 Mbps).
 */

import { useEffect, useState } from 'react';
import { App as AntdApp, Input, InputNumber, Modal, Select, Typography } from 'antd';
import { downloadPresets } from '../data/downloadPresets';
import { formatSize } from '../format';
import { useI18n } from '../i18n';
import type { SimClientType } from '../fleet-api';

const { Text } = Typography;

export interface SimulateSelectedModalProps {
  open: boolean;
  clientType: SimClientType;
  /** Selected client indices grouped per device (selection snapshot). */
  groups: Map<string, number[]>;
  defaultUrl: string;
  defaultRate: number;
  onCancel: () => void;
  /** Parent closes the modal and runs the per-device fan-out. */
  onStart: (url: string, rateLimitMbps: number) => void;
}

export default function SimulateSelectedModal({
  open,
  clientType,
  groups,
  defaultUrl,
  defaultRate,
  onCancel,
  onStart,
}: SimulateSelectedModalProps): JSX.Element {
  const { t } = useI18n();
  const { message } = AntdApp.useApp();
  const [url, setUrl] = useState(defaultUrl);
  const [rate, setRate] = useState(defaultRate);

  // Opening the dialog always starts from the current defaults (last fleet sim
  // config, or the first verified preset at 1 Mbps).
  useEffect(() => {
    if (!open) return;
    setUrl(defaultUrl);
    setRate(defaultRate);
  }, [open, defaultUrl, defaultRate]);

  const clients = [...groups.values()].reduce((sum, indices) => sum + indices.length, 0);
  const devices = groups.size;
  const typeLabel =
    clientType === 'wired' ? t('sim_client_type_wired') : t('sim_client_type_wireless');

  const submit = () => {
    const cleanUrl = url.trim();
    if (!cleanUrl) {
      message.warning(t('sim_url_required'));
      return;
    }
    if (!Number.isFinite(rate) || rate < 0.1) {
      message.warning(t('sim_rate_invalid'));
      return;
    }
    onStart(cleanUrl, rate);
  };

  return (
    <Modal
      open={open}
      title={t('sim_selected_title')}
      onCancel={onCancel}
      onOk={submit}
      okText={t('sim_selected_action')}
      cancelText={t('cancel')}
      width={620}
      centered
      destroyOnClose
    >
      <div data-sim-selected-modal={clientType}>
        <p className="sim__hint" data-sim-selected-hint="1">
          {t('sim_selected_hint', { type: typeLabel, clients, devices })}
        </p>

        <div className="sim__form">
          <Text type="secondary">{t('sim_preset')}</Text>
          <Select
            className="sim__preset"
            showSearch
            placeholder={t('sim_preset_placeholder')}
            optionFilterProp="label"
            value={null}
            onChange={(value) => {
              if (typeof value === 'string' && value) setUrl(value);
            }}
            options={downloadPresets.map((preset) => ({
              value: preset.url,
              label: `${preset.site} · ${preset.name} · ${formatSize(preset.bytes)}`,
            }))}
            aria-label={t('sim_preset')}
          />
        </div>
        <div className="sim__form">
          <Text type="secondary">{t('sim_url')}</Text>
          <Input
            className="sim__url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={t('sim_url_placeholder')}
            status={url.trim() ? undefined : 'error'}
            aria-label={t('sim_url')}
            data-sim-selected-url="1"
          />
        </div>
        <div className="sim__form">
          <Text type="secondary">{t('sim_rate_limit')}</Text>
          <InputNumber
            min={0.1}
            step={0.5}
            value={rate}
            onChange={(value) =>
              setRate(typeof value === 'number' && Number.isFinite(value) ? value : 1)
            }
            suffix="Mbps"
            aria-label={t('sim_rate_limit')}
            data-sim-selected-rate="1"
          />
        </div>
      </div>
    </Modal>
  );
}
