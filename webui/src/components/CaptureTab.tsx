/**
 * Capture page (抓包) — scope-aware (Task 11).
 *
 * The 2.4G / 5G band config (channel + bandwidth) and the save folder (a
 * shared path on this PC, browsed with the existing DirPickerModal) form one
 * scope action:
 *   - 开始抓包   → `runAcross(scopedIds, id => apiStartCapture(id, saveDir, bands))`
 *   - 停止抓包   → `runAcross(scopedIds, id => apiStopCapture(id, {all: true}))`
 *   - a single iface → `runAcross([deviceId], id => apiStopCapture(id, {iface}))`
 *     (its row button, or double-clicking a capturing row)
 *
 * The status table has one row per capture interface per scoped device:
 *   - the device column is a DeviceTag (colour bar + name/host);
 *   - rows are seeded per device with `GET /devices/{id}/capture/status` when
 *     the device enters scope and dropped when it leaves;
 *   - SSE `capture-stats` (device_id, iface, state, packets, size_bytes,
 *     channel?, bandwidth?) merges in place by `(device_id, iface)`;
 *   - a scoped device with no capture rows shows one idle placeholder row so
 *     the table always mirrors the scope;
 *   - per-device failures of any action are shown in the RunSummary banner
 *     (成功 n / 失败 m + failed device list), never swallowed.
 *
 * Channels are pre-selected from the first scoped device's radio config, and
 * the default save-dir hints come from that device's state (the path itself is
 * local to the PC, so every device shares it).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntdApp, Button, Checkbox, Input, Select, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { hasRealChannel, mergeCaptureStatsRow } from '../capture-merge';
import { on } from '../events';
import {
  apiGetCaptureStatus,
  apiStartCapture,
  apiStopCapture,
  type CaptureBandConfig,
  type CaptureState,
  type CaptureStatus,
} from '../fleet-api';
import { useFleet } from '../fleet-context';
import { runAcross, runErrorText, type RunResult } from '../fleet-run';
import { formatSize } from '../format';
import { useI18n } from '../i18n';
import { fitColumnWidths, useTableWidth } from '../use-table-width';
import type { PageKey } from './NavRail';
import DeviceTag, { deviceLabel } from './DeviceTag';
import DirPickerModal from './DirPickerModal';
import Panel from './Panel';
import RunSummary from './RunSummary';
import StatusChip from './StatusChip';

const { Text } = Typography;

const CHANNELS_2G = Array.from({ length: 13 }, (_, i) => i + 1);
const CHANNELS_5G = [36, 40, 44, 48, 149, 153, 157, 161, 165];
const BANDWIDTHS = ['HT20', 'HT40+', '80MHz', '160MHz'];

/** Minimum merged table width; below it the table scrolls sideways. */
const MIN_TABLE_WIDTH = 900;
/** Column weights (device, iface, state, channel, packets, size, action). */
const COL_WEIGHTS = [0.24, 0.13, 0.17, 0.1, 0.13, 0.13, 0.1];
/** Above this many rows the table switches to AntD's virtual body. */
const VIRTUAL_THRESHOLD = 200;

type CaptureRow = CaptureStatus & { device_id: string; placeholder?: boolean };
type BusyOp = 'start' | 'stopAll' | 'stopIface';

export interface CaptureTabProps {
  onNavigate: (page: PageKey) => void;
}

export default function CaptureTab({ onNavigate }: CaptureTabProps): JSX.Element {
  const { t } = useI18n();
  const { message } = AntdApp.useApp();
  const { fleet, scoped, toggle, device, loading, error, refresh } = useFleet();
  const firstScoped = scoped[0];

  const scopedIds = useMemo(() => scoped.map((d) => d.id), [scoped]);
  const scopeKey = scopedIds.join('\u0001');
  const scopeKeyRef = useRef(scopeKey);
  scopeKeyRef.current = scopeKey;
  const scopeRef = useRef<string[]>(scopedIds);
  scopeRef.current = scopedIds;

  const [use2g, setUse2g] = useState(true);
  const [followRadio, setFollowRadio] = useState(true);
  const [ch2g, setCh2g] = useState<number>(1);
  const [bw2g, setBw2g] = useState<string>('HT20');
  const [use5g, setUse5g] = useState(true);
  const [ch5g, setCh5g] = useState<number>(36);
  const [bw5g, setBw5g] = useState<string>('80MHz');
  const [saveDir, setSaveDir] = useState('');
  const [browseOpen, setBrowseOpen] = useState(false);
  const [rowsByDevice, setRowsByDevice] = useState<Record<string, CaptureStatus[]>>({});
  const [busy, setBusy] = useState<BusyOp | null>(null);
  const [runResults, setRunResults] = useState<RunResult<unknown>[] | null>(null);

  // Per-device load token (bumped by every GET, invalidated by SSE/scope exit)
  // so a slow status response can never resurrect rows of a device that left
  // scope or overwrite a fresher SSE `capture-stats` push.
  const tokensRef = useRef<Record<string, number>>({});
  const seqRef = useRef(0);
  const prevScopeRef = useRef<string[]>([]);
  const appliedRadiosRef = useRef('');

  // ── Scope membership: drop rows that left, seed devices that entered ──
  useEffect(() => {
    const prev = prevScopeRef.current;
    prevScopeRef.current = scopedIds;
    const wanted = new Set(scopedIds);

    const left = prev.filter((id) => !wanted.has(id));
    if (left.length > 0) {
      for (const id of left) delete tokensRef.current[id];
      setRowsByDevice((current) => {
        let changed = false;
        const next: Record<string, CaptureStatus[]> = {};
        for (const [id, items] of Object.entries(current)) {
          if (wanted.has(id)) next[id] = items;
          else changed = true;
        }
        return changed ? next : current;
      });
    }

    for (const id of scopedIds) {
      if (prev.includes(id)) continue;
      const token = (seqRef.current += 1);
      tokensRef.current[id] = token;
      void apiGetCaptureStatus(id)
        .then((items) => {
          if (tokensRef.current[id] !== token || !scopeRef.current.includes(id)) return;
          delete tokensRef.current[id];
          setRowsByDevice((current) => ({
            ...current,
            [id]: Array.isArray(items) ? items : [],
          }));
        })
        .catch(() => {
          // Offline / not connected: the device keeps its idle placeholder row
          // and gets retried on the next scope entry or action.
          if (tokensRef.current[id] === token) delete tokensRef.current[id];
        });
    }
  }, [scopedIds]);

  // ── SSE `capture-stats`: merge one interface in place by (device, iface) ──
  useEffect(() => {
    return on('capture-stats', (event) => {
      const deviceId = event.device_id;
      if (!deviceId || !scopeRef.current.includes(deviceId)) return;
      // A push that carries a real capture channel is at least as fresh as any
      // status GET still in flight for this device, so it may discard that
      // response. A frame with `channel` 0/absent (older backend, partial
      // payload, or a run already cleared when its final stats frame was
      // emitted) must NOT invalidate the pending GET, and must not flip the
      // row's real channel/bandwidth back to 0 / "".
      if (hasRealChannel(event)) delete tokensRef.current[deviceId];
      setRowsByDevice((current) => {
        const previous = current[deviceId] ?? [];
        const index = previous.findIndex((row) => row.iface === event.iface);
        const base = index >= 0 ? previous[index] : undefined;
        const merged = mergeCaptureStatsRow(base, event);
        const items =
          index >= 0
            ? previous.map((row, i) => (i === index ? merged : row))
            : [...previous, merged];
        return { ...current, [deviceId]: items };
      });
    });
  }, []);

  // ── A scope change invalidates the previous action's per-device summary ──
  useEffect(() => {
    setRunResults(null);
  }, [scopeKey]);

  // ── Pre-select channels from the first scoped device's radio config ──
  const radios = firstScoped?.radios;
  const firstScopedId = firstScoped?.id;
  useEffect(() => {
    const list = radios ?? [];
    const signature = `${firstScopedId ?? ''}:${JSON.stringify(
      list.map((r) => [r.name, r.band, r.channel])
    )}`;
    if (signature === appliedRadiosRef.current) return;
    appliedRadiosRef.current = signature;
    for (const r of list) {
      if (r.band === '2g' && CHANNELS_2G.includes(r.channel)) setCh2g(r.channel);
      else if (r.band === '5g' && CHANNELS_5G.includes(r.channel)) setCh5g(r.channel);
    }
  }, [radios, firstScopedId]);

  // ── Reload the status of the devices an action just touched ──
  const reloadDevices = useCallback(async (ids: string[]): Promise<void> => {
    await Promise.all(
      ids.map(async (id) => {
        if (!scopeRef.current.includes(id)) return;
        const token = (seqRef.current += 1);
        tokensRef.current[id] = token;
        try {
          const items = await apiGetCaptureStatus(id);
          if (tokensRef.current[id] !== token || !scopeRef.current.includes(id)) return;
          delete tokensRef.current[id];
          setRowsByDevice((current) => ({
            ...current,
            [id]: Array.isArray(items) ? items : [],
          }));
        } catch {
          // Keep the current rows on a failed status probe.
          if (tokensRef.current[id] === token) delete tokensRef.current[id];
        }
      })
    );
  }, []);

  const labelFor = useCallback((id: string) => deviceLabel(device(id), id), [device]);

  /** Show the run summary + a toast: success copy, or the partial-failure hint. */
  const finishRun = useCallback(
    (results: RunResult<unknown>[], okText: string) => {
      setRunResults(results);
      const ok = results.filter((r) => r.ok).length;
      const failed = results.length - ok;
      if (failed === 0) {
        if (ok > 0) message.success(okText);
      } else {
        message.warning(t('run_partial_toast', { ok, failed }));
      }
    },
    [message, t]
  );

  // ── Actions (all scope actions fan out with runAcross) ──
  const onStart = async () => {
    if (busy || scopedIds.length === 0) return;
    if (!use2g && !use5g) {
      message.warning(t('cap_need_band'));
      return;
    }
    const bands: { '2g'?: CaptureBandConfig; '5g'?: CaptureBandConfig } = {};
    if (use2g) bands['2g'] = { channel: ch2g, bandwidth: bw2g, follow_radio: followRadio };
    if (use5g) bands['5g'] = { channel: ch5g, bandwidth: bw5g, follow_radio: followRadio };
    const key = scopeKey;
    const dir = saveDir.trim();
    setBusy('start');
    setRunResults(null);
    try {
      const results = await runAcross(scopedIds, (id) => apiStartCapture(id, dir, bands));
      const okIds = results.filter((r) => r.ok).map((r) => r.id);
      await reloadDevices(okIds);
      if (scopeKeyRef.current !== key) return;
      finishRun(results, t('cap_started_across', { devices: okIds.length }));
    } catch (e) {
      message.error(t('cap_start_failed', { error: runErrorText(e) }), 6);
    } finally {
      setBusy(null);
    }
  };

  const onStopAll = async () => {
    if (busy || scopedIds.length === 0) return;
    const key = scopeKey;
    setBusy('stopAll');
    setRunResults(null);
    try {
      const results = await runAcross(scopedIds, (id) => apiStopCapture(id, { all: true }));
      const okIds = results.filter((r) => r.ok).map((r) => r.id);
      await reloadDevices(okIds);
      if (scopeKeyRef.current !== key) return;
      finishRun(results, t('cap_stopped_across', { devices: okIds.length }));
    } catch (e) {
      message.error(t('cap_stop_failed', { error: runErrorText(e) }), 6);
    } finally {
      setBusy(null);
    }
  };

  const onStopIface = useCallback(
    async (deviceId: string, iface: string) => {
      if (busy) return;
      const key = scopeKey;
      setBusy('stopIface');
      setRunResults(null);
      try {
        const results = await runAcross([deviceId], (id) => apiStopCapture(id, { iface }));
        const okIds = results.filter((r) => r.ok).map((r) => r.id);
        await reloadDevices(okIds);
        if (scopeKeyRef.current !== key) return;
        finishRun(results, t('cap_stopped_ok'));
      } catch (e) {
        message.error(t('cap_stop_failed', { error: runErrorText(e) }), 6);
      } finally {
        setBusy(null);
      }
    },
    [busy, finishRun, message, reloadDevices, scopeKey, t]
  );

  // ── Merged rows: scoped order; a device without captures shows one idle row ──
  const rows = useMemo<CaptureRow[]>(() => {
    const out: CaptureRow[] = [];
    for (const d of scoped) {
      const items = rowsByDevice[d.id];
      if (items && items.length > 0) {
        for (const item of items) out.push({ ...item, device_id: d.id });
      } else {
        out.push({
          device_id: d.id,
          iface: '—',
          state: 'idle',
          channel: 0,
          packets: 0,
          size_bytes: 0,
          placeholder: true,
        });
      }
    }
    return out;
  }, [scoped, rowsByDevice]);

  const capturingIfaces = rows.filter((r) => r.state === 'capturing').length;
  const capturing = capturingIfaces > 0;

  // ── Table width / virtual mode ──
  const [tableRef, tableX] = useTableWidth(MIN_TABLE_WIDTH);
  const virtual = rows.length > VIRTUAL_THRESHOLD;
  const colWidths = useMemo(() => {
    const [deviceW, ifaceW, stateW, channelW, packetsW, sizeW, actionW] = fitColumnWidths(
      tableX,
      COL_WEIGHTS
    );
    return {
      device: deviceW,
      iface: ifaceW,
      state: stateW,
      channel: channelW,
      packets: packetsW,
      size: sizeW,
      action: actionW,
    };
  }, [tableX]);

  const columns: ColumnsType<CaptureRow> = useMemo(
    () => [
      {
        title: t('clients_col_device'),
        key: 'device',
        width: colWidths.device,
        render: (_value: unknown, row: CaptureRow) => <DeviceTag deviceId={row.device_id} />,
      },
      {
        title: t('cap_col_iface'),
        dataIndex: 'iface',
        key: 'iface',
        width: colWidths.iface,
        render: (value: string, row: CaptureRow) =>
          row.placeholder ? <span className="cap__muted">—</span> : value,
        onCell: () => ({ className: 'mono' }),
        onHeaderCell: () => ({ className: 'mono' }),
      },
      {
        title: t('cap_col_state'),
        dataIndex: 'state',
        key: 'state',
        width: colWidths.state,
        render: (value: CaptureState, row: CaptureRow) =>
          value === 'capturing' ? (
            <StatusChip tone="live" pulse>
              {t('cap_capturing')}
            </StatusChip>
          ) : (
            <StatusChip tone="neutral">
              {value === 'stopped' && !row.placeholder ? t('cap_stopped') : t('cap_idle')}
            </StatusChip>
          ),
      },
      {
        title: t('cap_col_channel'),
        dataIndex: 'channel',
        key: 'channel',
        width: colWidths.channel,
        render: (value: number, row: CaptureRow) =>
          row.placeholder ? <span className="cap__muted">—</span> : value,
        onCell: () => ({ className: 'mono' }),
        onHeaderCell: () => ({ className: 'mono' }),
      },
      {
        title: t('cap_col_packets'),
        dataIndex: 'packets',
        key: 'packets',
        width: colWidths.packets,
        render: (value: number, row: CaptureRow) =>
          row.placeholder ? (
            <span className="cap__muted">—</span>
          ) : (
            <span className="mono">{value.toLocaleString()}</span>
          ),
      },
      {
        title: t('cap_col_size'),
        dataIndex: 'size_bytes',
        key: 'size_bytes',
        width: colWidths.size,
        render: (value: number, row: CaptureRow) =>
          row.placeholder ? <span className="cap__muted">—</span> : formatSize(value),
        onCell: () => ({ className: 'mono' }),
        onHeaderCell: () => ({ className: 'mono' }),
      },
      {
        title: t('cap_col_action'),
        key: 'action',
        width: colWidths.action,
        render: (_value: unknown, row: CaptureRow) =>
          row.state === 'capturing' && !row.placeholder ? (
            <Button
              type="link"
              danger
              size="small"
              disabled={busy !== null}
              onClick={() => void onStopIface(row.device_id, row.iface)}
              title={t('cap_row_stop_title')}
              data-action="cap-stop-iface"
              data-stop-device={row.device_id}
              data-stop-iface={row.iface}
            >
              {t('cap_row_stop')}
            </Button>
          ) : (
            <span className="cap__muted">—</span>
          ),
      },
    ],
    [t, colWidths, busy, onStopIface]
  );

  const defaultSaveDir = firstScoped?.default_save_dir ?? 'captures';
  const controlsLocked = capturing || busy !== null;
  const hasDevices = fleet.devices.length > 0;

  let content: JSX.Element;
  if (loading && !hasDevices) {
    content = (
      <div className="page-empty page-empty--loading" role="status" aria-live="polite">
        <p className="page-empty__text">{t('shell_loading')}</p>
      </div>
    );
  } else if (error && !hasDevices) {
    content = (
      <div className="page-empty page-empty--error" role="alert">
        <p className="page-empty__text">{t('shell_load_failed', { error })}</p>
        <button type="button" className="btn-amber" onClick={() => void refresh()}>
          {t('refresh')}
        </button>
      </div>
    );
  } else if (!hasDevices) {
    content = (
      <div className="page-empty" data-cap-empty="1">
        <p className="page-empty__text">{t('empty_no_devices')}</p>
        <button type="button" className="btn-amber" onClick={() => onNavigate('devices')}>
          {t('empty_go_devices')}
        </button>
      </div>
    );
  } else if (scoped.length === 0) {
    content = (
      <div className="clients__empty-scope" data-cap-scope-empty="1">
        <p className="clients__hint-text">{t('clients_scope_empty')}</p>
        <div className="clients__chips">
          {fleet.devices.map((d) => (
            <button
              key={d.id}
              type="button"
              className="clients__chip"
              data-add-channel={d.id}
              onClick={() => toggle(d.id)}
              title={t('scope_add')}
            >
              <DeviceTag deviceId={d.id} />
              <span className="clients__chip-act">{t('scope_add')}</span>
            </button>
          ))}
        </div>
      </div>
    );
  } else {
    content = (
      <>
        <Panel title={t('cap_config')}>
          <div className="cap__form" data-cap-form="1">
            <div className="cap__band">
              <Checkbox
                checked={followRadio}
                disabled={controlsLocked}
                onChange={(e) => setFollowRadio(e.target.checked)}
                aria-describedby="cap-radio-guide"
              >
                {t('cap_follow_radio')}
              </Checkbox>
            </div>
            <div
              id="cap-radio-guide"
              className={followRadio ? 'cap__radio-guide' : 'cap__radio-guide cap__radio-guide--manual'}
              aria-live="polite"
            >
              <p className="cap__radio-rule">{t('cap_radio_shared')}</p>
              <p>{t(followRadio ? 'cap_radio_follow_hint' : 'cap_radio_manual_hint')}</p>
              <p className="cap__radio-capacity">{t('cap_radio_capacity_hint')}</p>
            </div>
            {[
              {
                label: t('cap_2g'),
                enabled: use2g,
                setEnabled: setUse2g,
                channel: ch2g,
                setChannel: setCh2g,
                channels: CHANNELS_2G,
                bandwidth: bw2g,
                setBandwidth: setBw2g,
              },
              {
                label: t('cap_5g'),
                enabled: use5g,
                setEnabled: setUse5g,
                channel: ch5g,
                setChannel: setCh5g,
                channels: CHANNELS_5G,
                bandwidth: bw5g,
                setBandwidth: setBw5g,
              },
            ].map((band) => (
              <div className="cap__band" key={band.label}>
                <Checkbox
                  checked={band.enabled}
                  disabled={controlsLocked}
                  onChange={(e) => band.setEnabled(e.target.checked)}
                >
                  {band.label}
                </Checkbox>
                {!followRadio && (
                  <>
                    <label className="cap__field">
                      <Text type="secondary">{t('cap_channel')}</Text>
                      <Select
                        style={{ width: 90 }}
                        value={band.channel}
                        disabled={controlsLocked || !band.enabled}
                        onChange={band.setChannel}
                        options={band.channels.map((ch) => ({ value: ch, label: String(ch) }))}
                        aria-label={`${band.label} ${t('cap_channel')}`}
                      />
                    </label>
                    <label className="cap__field">
                      <Text type="secondary">{t('cap_bandwidth')}</Text>
                      <Select
                        style={{ width: 110 }}
                        value={band.bandwidth}
                        disabled={controlsLocked || !band.enabled}
                        onChange={band.setBandwidth}
                        options={BANDWIDTHS.map((bw) => ({ value: bw, label: bw }))}
                        aria-label={`${band.label} ${t('cap_bandwidth')}`}
                      />
                    </label>
                  </>
                )}
              </div>
            ))}
          </div>

          <div className="cap__save">
            <Text type="secondary" style={{ whiteSpace: 'nowrap' }}>
              {t('cap_save_path')}
            </Text>
            <Input
              className="cap__save-input"
              value={saveDir}
              disabled={controlsLocked}
              placeholder={t('cap_save_path_placeholder', { default_dir: defaultSaveDir })}
              onChange={(e) => setSaveDir(e.target.value)}
              aria-label={t('cap_save_path')}
            />
            <Button disabled={controlsLocked} onClick={() => setBrowseOpen(true)}>
              {t('cap_browse')}
            </Button>
            {firstScoped?.default_save_dir ? (
              <Text type="secondary">
                {t('default_save_dir', { dir: firstScoped.default_save_dir })}
              </Text>
            ) : null}
            {firstScoped?.default_save_dir_resolved ? (
              <Text type="secondary">
                {t('resolved_save_dir', { dir: firstScoped.default_save_dir_resolved })}
              </Text>
            ) : null}
          </div>
          <DirPickerModal
            open={browseOpen}
            onSelect={(path) => {
              setSaveDir(path);
              setBrowseOpen(false);
            }}
            onCancel={() => setBrowseOpen(false)}
          />

          <div className="cap__actions" data-cap-actions="1">
            <Button
              type="primary"
              loading={busy === 'start'}
              disabled={busy !== null || scopedIds.length === 0 || capturing}
              onClick={() => void onStart()}
              data-action="cap-start"
              title={t('scope_action_hint')}
            >
              {t('cap_start')}
            </Button>
            <Button
              danger
              loading={busy === 'stopAll'}
              disabled={busy !== null || scopedIds.length === 0 || !capturing}
              onClick={() => void onStopAll()}
              data-action="cap-stop-all"
              title={t('scope_action_hint')}
            >
              {t('cap_stop')}
            </Button>
            <Text type="secondary" className="cap__hint">
              {t('cap_stop_iface_hint')} {t('cap_scope_hint')}
            </Text>
          </div>
        </Panel>

        <Panel
          title={t('cap_status')}
          meta={
            <span className="mono" data-cap-meta="1">
              {t('cap_status_meta', { capturing: capturingIfaces })}
            </span>
          }
        >
          <div className="clients__table-wrap" ref={tableRef} data-cap-table="1">
            <Table<CaptureRow>
              className="clients__table"
              size="small"
              rowKey={(record) => `${record.device_id}:${record.iface}`}
              columns={columns}
              dataSource={rows}
              pagination={false}
              virtual={virtual}
              scroll={{ x: tableX, y: 560 }}
              locale={{ emptyText: t('cap_no_rows') }}
              onRow={(record) => ({
                onDoubleClick: () => {
                  if (record.state === 'capturing' && !record.placeholder) {
                    void onStopIface(record.device_id, record.iface);
                  }
                },
              })}
            />
          </div>
        </Panel>
      </>
    );
  }

  return (
    <div className="page page--capture" data-page="capture">
      <header className="page-head">
        <h1 className="page-head__title">{t('nav_capture')}</h1>
        <span className="page-head__rule" aria-hidden="true" />
        {hasDevices ? (
          <span className="page-head__count" data-cap-scope-count={scoped.length}>
            {t('scope_devices_meta', { devices: scoped.length })}
          </span>
        ) : null}
      </header>

      {runResults ? (
        <RunSummary
          results={runResults}
          labelFor={labelFor}
          onDismiss={() => setRunResults(null)}
        />
      ) : null}

      {content}
    </div>
  );
}
