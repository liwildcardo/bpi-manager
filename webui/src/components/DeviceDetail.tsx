/**
 * DeviceDetail — per-device system maintenance view, ported from the old
 * single-device `SystemTab`: board info, system stats, temperatures, fan
 * control, LAN IP change and offline APK package installation.
 *
 * Everything is addressed by `deviceId` through the fleet API; the live
 * session snapshot (`connected` / `captures` / `locks`) comes from
 * `useFleet()`. System info is polled every 5 s while the SSH session is
 * connected and cleared when it drops, so stale readings never look live.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  App as AntdApp,
  Button,
  Descriptions,
  Input,
  Progress,
  Radio,
  Space,
  Spin,
  Typography,
  Upload,
} from 'antd';
import { InboxOutlined, ReloadOutlined } from '@ant-design/icons';
import type { UploadFile } from 'antd';
import {
  ApiError,
  apiGetSystemInfo,
  apiInstallPackages,
  apiSetFan,
  apiSetLanIp,
  apiUpdateDevice,
  type SystemInfoData,
} from '../fleet-api';
import { useFleet } from '../fleet-context';
import { useI18n } from '../i18n';
import { formatUptime } from '../format';
import Panel from './Panel';

const { Text } = Typography;

/** System info poll interval while connected (same as the old SystemTab). */
const SYS_POLL_MS = 5000;

export interface DeviceDetailProps {
  deviceId: string;
}

function targetLabel(device: { name?: string; host: string }): string {
  return device.name ? `${device.name} (${device.host})` : device.host;
}

export default function DeviceDetail({ deviceId }: DeviceDetailProps): JSX.Element {
  const { t } = useI18n();
  const { device: findDevice, refresh } = useFleet();
  const { message } = AntdApp.useApp();
  const device = findDevice(deviceId);
  const connected = Boolean(device?.connected);

  const [sys, setSys] = useState<SystemInfoData | null>(null);
  const [sysLoading, setSysLoading] = useState(false);
  const [sysError, setSysError] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [fanBusy, setFanBusy] = useState(false);
  const [lanIp, setLanIp] = useState('');
  const [lanBusy, setLanBusy] = useState(false);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [pkgBusy, setPkgBusy] = useState(false);
  const [pkgPct, setPkgPct] = useState<number | null>(null);

  // Monotonic request id: a response from an older device/poll cycle must
  // never overwrite the current device's readings (or a cleared frame).
  const sysSeq = useRef(0);
  const loadSys = useCallback(async (): Promise<boolean> => {
    const seq = ++sysSeq.current;
    try {
      const data = await apiGetSystemInfo(deviceId);
      if (seq !== sysSeq.current) return false;
      setSys(data);
      setSysError(false);
      return true;
    } catch {
      if (seq === sysSeq.current) setSysError(true);
      return false;
    }
  }, [deviceId]);

  // One poll per open detail: fetch on (re)connect, then every 5 s.
  useEffect(() => {
    sysSeq.current += 1;
    setSys(null);
    setSysError(false);
    setSysLoading(false);
    setLanIp('');
    setFileList([]);
    setPkgPct(null);
    if (!connected) return;

    let live = true;
    setSysLoading(true);
    void loadSys().finally(() => {
      if (live) setSysLoading(false);
    });
    const timer = setInterval(() => {
      void loadSys();
    }, SYS_POLL_MS);
    return () => {
      live = false;
      sysSeq.current += 1;
      clearInterval(timer);
    };
  }, [connected, deviceId, loadSys]);

  if (!device) {
    return (
      <div className="devdetail" data-device-detail={deviceId}>
        <p className="devdetail__note">{t('dev_not_found')}</p>
      </div>
    );
  }

  const captureRunning = (device.captures ?? []).some((c) => c.state === 'capturing');
  const lanLocked = Boolean(device.locks?.lan_ip);

  // ── Manual refresh ──
  const onRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await loadSys();
    } finally {
      setRefreshing(false);
    }
  };

  // ── Fan ──
  const onFanChange = async (mode: 'auto' | 'on' | 'off') => {
    if (fanBusy) return;
    setFanBusy(true);
    try {
      await apiSetFan(deviceId, mode);
      await loadSys();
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
    // Pressing Enter in the input must respect the same disabled state as the
    // Apply button: no LAN operation while the session is disconnected.
    if (!connected || !ip || lanBusy) return;
    if (captureRunning || lanLocked) {
      message.warning(t('lan_ip_busy'));
      return;
    }
    setLanBusy(true);
    try {
      await apiSetLanIp(deviceId, ip);
      // The backend moves the live session to the new address but its
      // inventory record still holds the old host. Keep the record in step so
      // the device table and future (re)connects target the new IP. If this
      // bookkeeping fails the IP change itself already succeeded — warn
      // instead of reporting a failed LAN change.
      try {
        await apiUpdateDevice(deviceId, { host: ip });
      } catch (e) {
        const detail = e instanceof ApiError ? e.message : String(e);
        message.warning(t('dev_lan_ip_record_failed', { ip, error: detail }), 12);
      }
      message.success(t('lan_ip_success', { ip }), 8);
      setLanIp('');
      await refresh();
      await loadSys();
    } catch (e) {
      // Job errors only carry `message` (no `stage` in the fleet backend), so
      // the old `stage === 'reconnect'` branch was unreachable dead code.
      const detail = e instanceof ApiError ? e.message : String(e);
      message.error(t('lan_ip_write_error', { error: detail }), 8);
    } finally {
      setLanBusy(false);
    }
  };

  // ── Package install ──
  const onPkgInstall = async () => {
    if (pkgBusy) return;
    const files = fileList
      .map((f) => f.originFileObj)
      .filter((f): f is NonNullable<typeof f> => Boolean(f));
    if (files.length === 0) {
      message.warning(t('pkg_no_files_selected'));
      return;
    }
    setPkgBusy(true);
    setPkgPct(null);
    try {
      await apiInstallPackages(deviceId, files, (job) => {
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

  // ── Derived display values ──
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
    <div className="devdetail" data-device-detail={deviceId}>
      <header className="devdetail__head">
        <h3 className="devdetail__title">{t('dev_detail_title')}</h3>
        <span className="devdetail__target mono">{targetLabel(device)}</span>
        <div className="devdetail__meta">
          {connected && sysLoading && !sys ? (
            <span className="devdetail__note" role="status" aria-live="polite">
              {t('dev_sys_loading')}
            </span>
          ) : null}
          {connected && sysError ? (
            <span
              className="devdetail__note devdetail__note--warn"
              role="status"
              aria-live="polite"
              data-detail-sys-note={sys ? 'stale' : 'unavailable'}
            >
              {/* A failed poll after a good frame keeps the last readings — say
                  so, or stale numbers would look live. */}
              {sys ? t('dev_sys_stale') : t('dev_sys_unavailable')}
            </span>
          ) : null}
        </div>
      </header>

      {!connected ? (
        <Alert
          type="info"
          showIcon
          message={t('dev_detail_disconnected')}
          data-detail-disconnected="1"
        />
      ) : null}

      <div className="devdetail__grid">
        <div data-detail-panel="board">
          <Panel
            title={t('board_info')}
            meta={
              <Button
                icon={<ReloadOutlined />}
                loading={refreshing}
                disabled={!connected}
                onClick={() => void onRefresh()}
                data-detail-action="refresh"
              >
                {t('refresh')}
              </Button>
            }
          >
            <Descriptions column={1} size="small" colon>
              <Descriptions.Item label={t('model')}>{board?.model ?? '—'}</Descriptions.Item>
              <Descriptions.Item label={t('os')}>
                {board
                  ? `${board.release?.distribution ?? ''} ${board.release?.version ?? ''}`.trim() || '—'
                  : '—'}
              </Descriptions.Item>
              <Descriptions.Item label={t('kernel')}>
                <span className="mono">{board?.kernel ?? '—'}</span>
              </Descriptions.Item>
            </Descriptions>
          </Panel>
        </div>

        <div data-detail-panel="stats">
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
                    ? t('dev_mem_usage', {
                        avail: availMemMb.toFixed(0),
                        total: totalMemMb.toFixed(0),
                        pct: usedPct.toFixed(0),
                      })
                    : '—'}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label={t('storage')}>
                <span className="mono">
                  {root
                    ? t('dev_storage_free', { free: freeMb.toFixed(0), total: totalMb.toFixed(0) })
                    : '—'}
                </span>
              </Descriptions.Item>
            </Descriptions>
          </Panel>
        </div>

        <div data-detail-panel="temperature">
          <Panel title={t('temperature')}>
            <Descriptions column={1} size="small" colon>
              <Descriptions.Item label="CPU">
                <Space>
                  <span className="mono">
                    {sys?.temperatures?.cpu != null ? `${cpuTemp.toFixed(0)}°C` : '—'}
                  </span>
                  {cpuTemp > 80 ? <span aria-label="hot">⚠️</span> : null}
                </Space>
              </Descriptions.Item>
              <Descriptions.Item label="WiFi 2.4G">
                <span className="mono">
                  {sys?.temperatures?.wifi_2g != null
                    ? `${sys.temperatures.wifi_2g.toFixed(0)}°C`
                    : '—'}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label="WiFi 5G">
                <span className="mono">
                  {sys?.temperatures?.wifi_5g != null
                    ? `${sys.temperatures.wifi_5g.toFixed(0)}°C`
                    : '—'}
                </span>
              </Descriptions.Item>
            </Descriptions>
          </Panel>
        </div>

        {sys?.fan?.visible ? (
          <div data-detail-panel="fan">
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
          </div>
        ) : null}

        <div data-detail-panel="lan">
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
                aria-label={t('new_lan_ip')}
                data-detail-input="lan-ip"
              />
              <Button
                type="primary"
                loading={lanBusy}
                disabled={!connected || lanLocked || captureRunning || !lanIp.trim()}
                onClick={() => void onLanApply()}
                data-detail-action="lan-apply"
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
        </div>

        <div data-detail-panel="pkg">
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
              <Text type="secondary" style={{ fontSize: 12 }}>
                {t('pkg_hint')}
              </Text>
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
                data-detail-action="pkg-install"
              >
                {t('pkg_install_btn')}
              </Button>
            </Space>
          </Panel>
        </div>
      </div>
    </div>
  );
}
