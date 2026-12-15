/**
 * System tab: board info, system stats, temperatures, fan control,
 * LAN IP change and offline APK package installation.
 */

import { useState } from 'react';
import {
  App as AntdApp,
  Alert,
  Button,
  Col,
  Descriptions,
  Input,
  Progress,
  Radio,
  Row,
  Space,
  Spin,
  Typography,
  Upload,
} from 'antd';
import { InboxOutlined, ReloadOutlined } from '@ant-design/icons';
import type { UploadFile } from 'antd';
import {
  ApiError,
  apiInstallPackages,
  apiSetFan,
  apiSetLanIp,
} from '../api';
import { useAppContext } from '../app-context';
import { useI18n } from '../i18n';
import { formatUptime } from '../format';
import Panel from './Panel';

const { Text } = Typography;

export default function SystemTab() {
  const { t } = useI18n();
  const { appState, connected, refreshState, sys, refreshSystem } = useAppContext();
  const { message } = AntdApp.useApp();

  const [refreshing, setRefreshing] = useState(false);
  const [fanBusy, setFanBusy] = useState(false);
  const [lanIp, setLanIp] = useState('');
  const [lanBusy, setLanBusy] = useState(false);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [pkgBusy, setPkgBusy] = useState(false);
  const [pkgPct, setPkgPct] = useState<number | null>(null);

  const onRefresh = async () => {
    setRefreshing(true);
    try {
      await refreshSystem();
    } finally {
      setRefreshing(false);
    }
  };

  const captureRunning = (appState?.captures ?? []).some((c) => c.state === 'capturing');
  const locks = appState?.locks;
  const lanLocked = Boolean(locks?.lan_ip);

  // ── Fan ──
  const onFanChange = async (mode: 'auto' | 'on' | 'off') => {
    setFanBusy(true);
    try {
      await apiSetFan(mode);
      await refreshSystem();
      const label = mode === 'auto' ? t('fan_auto') : mode === 'on' ? t('fan_on') : t('fan_off');
      message.success(t('fan_mode_set', { mode: label }));
    } catch {
      message.error(t('fan_mode_failed'));
    } finally {
      setFanBusy(false);
    }
  };

  // ── LAN IP ──
  const onLanApply = async () => {
    const ip = lanIp.trim();
    if (!ip) return;
    if (captureRunning || lanLocked) {
      message.warning(t('lan_ip_busy'));
      return;
    }
    setLanBusy(true);
    try {
      await apiSetLanIp(ip);
      message.success(t('lan_ip_success', { ip }), 8);
      setLanIp('');
      await refreshState();
      void refreshSystem();
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError(String(e));
      if (err.stage === 'reconnect') {
        message.error(t('lan_ip_reconnect_error', { ip, error: err.message }), 12);
      } else {
        message.error(t('lan_ip_write_error', { error: err.message }), 8);
      }
    } finally {
      setLanBusy(false);
    }
  };

  // ── Package install ──
  const onPkgInstall = async () => {
    const files = fileList.map((f) => f.originFileObj).filter((f): f is NonNullable<typeof f> => Boolean(f));
    if (files.length === 0) {
      message.warning(t('pkg_no_files_selected'));
      return;
    }
    setPkgBusy(true);
    setPkgPct(null);
    try {
      await apiInstallPackages(files, (job) => {
        if (typeof job.progress === 'number') {
          const pct = job.progress <= 1 ? job.progress * 100 : job.progress;
          setPkgPct(Math.round(pct));
        }
      });
      message.success(t('pkg_install_ok'));
      setFileList([]);
    } catch {
      message.error(t('pkg_install_failed'));
    } finally {
      setPkgBusy(false);
      setPkgPct(null);
    }
  };

  // ── Derived display values (mirrors desktop formatting) ──
  const info = sys?.info;
  const mem = info?.memory;
  const totalMemMb = (mem?.total ?? 0) / 1024 / 1024;
  const availMemMb = (mem?.available ?? 0) / 1024 / 1024;
  const usedPct = totalMemMb > 0 ? (1 - availMemMb / totalMemMb) * 100 : 0;
  const root = info?.root;
  const freeMb = (root?.free ?? 0) / 1024;
  const totalMb = (root?.total ?? 0) / 1024;
  const cpuTemp = sys?.temperatures?.cpu ?? 0;
  const board = sys?.board;

  return (
    <div>
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={12}>
          <Panel
            title={t('board_info')}
            meta={
              <Button
                icon={<ReloadOutlined />}
                loading={refreshing}
                disabled={!connected}
                onClick={() => void onRefresh()}
              >
                {t('refresh')}
              </Button>
            }
          >
            <Descriptions column={1} size="small" colon>
              <Descriptions.Item label={t('model')}>{board?.model ?? '—'}</Descriptions.Item>
              <Descriptions.Item label={t('os')}>
                {board ? `${board.release?.distribution ?? ''} ${board.release?.version ?? ''}`.trim() || '—' : '—'}
              </Descriptions.Item>
              <Descriptions.Item label={t('kernel')}>
                <span className="mono">{board?.kernel ?? '—'}</span>
              </Descriptions.Item>
            </Descriptions>
          </Panel>
        </Col>

        <Col xs={24} lg={12}>
          <Panel title={t('system_stats')}>
            <Descriptions column={1} size="small" colon>
              <Descriptions.Item label={t('uptime')}>
                {info?.uptime != null ? formatUptime(info.uptime) : '—'}
              </Descriptions.Item>
              <Descriptions.Item label={t('cpu_load')}>
                <span className="mono">
                  {info?.load
                    ? `${info.load[0].toFixed(2)} / ${info.load[1].toFixed(2)} / ${info.load[2].toFixed(2)}`
                    : '—'}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label={t('memory')}>
                <span className="mono">
                  {mem
                    ? `${availMemMb.toFixed(0)}/${totalMemMb.toFixed(0)} MB (${usedPct.toFixed(0)}% used)`
                    : '—'}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label={t('storage')}>
                <span className="mono">{root ? `${freeMb.toFixed(0)}/${totalMb.toFixed(0)} MB free` : '—'}</span>
              </Descriptions.Item>
            </Descriptions>
          </Panel>
        </Col>

        <Col xs={24} lg={12}>
          <Panel title={t('temperature')}>
            <Descriptions column={1} size="small" colon>
              <Descriptions.Item label="CPU">
                <Space>
                  <span className="mono">{sys?.temperatures?.cpu != null ? `${cpuTemp.toFixed(0)}°C` : '—'}</span>
                  {cpuTemp > 80 ? <span>⚠️</span> : null}
                </Space>
              </Descriptions.Item>
              <Descriptions.Item label="WiFi 2.4G">
                <span className="mono">
                  {sys?.temperatures?.wifi_2g != null ? `${sys.temperatures.wifi_2g.toFixed(0)}°C` : '—'}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label="WiFi 5G">
                <span className="mono">
                  {sys?.temperatures?.wifi_5g != null ? `${sys.temperatures.wifi_5g.toFixed(0)}°C` : '—'}
                </span>
              </Descriptions.Item>
            </Descriptions>
          </Panel>
        </Col>

        {sys?.fan?.visible ? (
          <Col xs={24} lg={12}>
            <Panel title={t('fan_control')}>
              <Radio.Group
                buttonStyle="solid"
                value={sys.fan.mode}
                disabled={fanBusy || !connected}
                onChange={(e) => void onFanChange(e.target.value as 'auto' | 'on' | 'off')}
                options={[
                  { label: t('fan_auto'), value: 'auto' },
                  { label: t('fan_on'), value: 'on' },
                  { label: t('fan_off'), value: 'off' },
                ]}
              />
            </Panel>
          </Col>
        ) : null}

        <Col xs={24} lg={12}>
          <Panel title={t('lan_network')}>
            <Descriptions column={1} size="small" colon>
              <Descriptions.Item label={t('current_lan_ip')}>
                <span className="mono">{sys?.lan_ip ?? '—'}</span>
              </Descriptions.Item>
            </Descriptions>
            <Space wrap style={{ width: '100%', marginTop: 8 }}>
              <Text type="secondary" style={{ whiteSpace: 'nowrap' }}>
                {t('new_lan_ip')}
              </Text>
              <Input
                style={{ width: 180 }}
                placeholder="192.168.1.1"
                value={lanIp}
                onChange={(e) => setLanIp(e.target.value)}
                disabled={lanBusy || lanLocked}
                onPressEnter={() => void onLanApply()}
              />
              <Button
                type="primary"
                loading={lanBusy}
                disabled={!connected || lanLocked || captureRunning || !lanIp.trim()}
                onClick={() => void onLanApply()}
              >
                {t('apply')}
              </Button>
            </Space>
            <Alert
              style={{ marginTop: 8 }}
              type="warning"
              showIcon
              message={captureRunning ? t('lan_ip_busy') : t('lan_ip_warning')}
            />
          </Panel>
        </Col>

        <Col xs={24} lg={12}>
          <Panel title={t('pkg_install')}>
            <Space direction="vertical" style={{ width: '100%' }} size={8}>
              <Text type="secondary">{t('upload_apks')}</Text>
              <Upload.Dragger
                multiple
                accept=".apk"
                fileList={fileList}
                disabled={pkgBusy || !connected}
                beforeUpload={() => false}
                onChange={({ fileList: list }) => setFileList(list)}
                onRemove={(file) => {
                  setFileList((prev) => prev.filter((f) => f.uid !== file.uid));
                }}
              >
                <p className="ant-upload-drag-icon">
                  <InboxOutlined />
                </p>
                <p className="ant-upload-text">{t('select_apk_files')}</p>
              </Upload.Dragger>
              {pkgBusy ? (
                pkgPct !== null ? (
                  <Progress percent={pkgPct} status="active" />
                ) : (
                  <Space>
                    <Spin size="small" />
                    <Text type="secondary">{t('pkg_uploading')}</Text>
                  </Space>
                )
              ) : null}
              <Button
                type="primary"
                loading={pkgBusy}
                disabled={!connected || fileList.length === 0}
                onClick={() => void onPkgInstall()}
              >
                {t('pkg_install_btn')}
              </Button>
            </Space>
          </Panel>
        </Col>
      </Row>
    </div>
  );
}
