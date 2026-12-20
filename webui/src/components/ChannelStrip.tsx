/**
 * Channel strip — the K1 "channel console": the one and only control surface
 * for the global device scope. Rendered once above every functional page.
 *
 * Each channel (fixed 148px, horizontally scrollable) shows:
 *   lamp (grey offline / amber simulating / green online) + monospace IP,
 *   a 10-segment client-load meter, two readout lines (clients, state) and
 *   the 独奏 / 关闭 buttons. Closed channels are dashed grey; channels hidden
 *   by a solo are dimmed but not extinguished.
 *
 * Connection states in the readout area:
 *   - offline (`online=false`, not connected): grey lamp, solo disabled unless
 *     this device is already the solo target (so it can still be restored), the
 *     readout shows 离线 + 重试连接 (POST /devices/{id}/connect);
 *   - online but disconnected (e.g. after the user pressed 断开): green lamp,
 *     readout shows 未连接 + 连接 — never "Connecting…" unless a connect job is
 *     actually in flight; no 重试连接 button;
 *   - a connect job in flight (queue/running, from the SSE `job` event or a
 *     just-clicked connect button): readout shows 连接中…;
 *   - connected: clients count + 在线 · 未启动 / 在线 · 仿真中 / 在线 · 抓包中.
 *
 * The fixed right-end control cluster (全部 / 仅在线 / ＋添加) lives outside the
 * horizontally scrolling channel track, so with an unbounded number of
 * devices the add shortcut never scrolls out of sight (design §5.2).
 *
 * Hovering a channel shows its name, client count, last state and — once
 * fetched lazily on hover — the model / system version / CPU temperature.
 * The strip collapses like the bottom log bar: the card track hides (stays
 * mounted so aria-controls resolves), a summary line replaces the lamps and
 * counts, and the scope cluster switches to a horizontal row so the strip
 * drops to button height and the main panel gains the card height.
 * Scope mutations all go through `useFleet()` (POST /api/fleet/scope).
 */

import { useCallback, useRef, useState } from 'react';
import { App as AntdApp } from 'antd';
import { DownOutlined, UpOutlined } from '@ant-design/icons';
import {
  ApiError,
  apiConnect,
  apiGetSystemInfo,
  type DeviceState,
  type SystemInfoData,
} from '../fleet-api';
import { useFleet } from '../fleet-context';
import { useI18n } from '../i18n';
import type { PageKey } from './NavRail';

interface ChannelStripProps {
  onNavigate: (page: PageKey) => void;
}

interface ChannelProps {
  device: DeviceState;
  count: number;
  inScope: boolean;
  soloDimmed: boolean;
  isSolo: boolean;
  simRunning: boolean;
  info?: SystemInfoData;
  /** A connect job is actually in flight for this device (SSE job or click). */
  connecting: boolean;
  onLoadInfo: (device: DeviceState) => void;
  onToggle: (id: string) => void;
  onSolo: (id: string) => void;
  onConnect: (id: string) => void;
}

function Channel({
  device: d,
  count,
  inScope,
  soloDimmed,
  isSolo,
  simRunning,
  info,
  connecting,
  onLoadInfo,
  onToggle,
  onSolo,
  onConnect,
}: ChannelProps): JSX.Element {
  const { t } = useI18n();
  const connected = Boolean(d.connected);
  const offline = !(d.online || connected);
  const capturing = (d.captures ?? []).length > 0;
  // A running simulation implies a live session; ignore stale sim flags.
  const simActive = simRunning && connected;

  // State text doubles as the text/shape redundancy for the lamp. "Connecting…"
  // is reserved for an actual in-flight connect; online-but-disconnected is an
  // idle state of its own (green lamp, 未连接 + 连接).
  let statusText: string;
  if (connected) {
    if (simActive) statusText = t('ch_sim_running');
    else if (capturing) statusText = t('ch_capturing');
    else statusText = t('ch_idle');
  } else if (connecting) {
    statusText = t('ch_connecting');
  } else if (offline) {
    statusText = t('ch_offline');
  } else {
    statusText = t('ch_disconnected');
  }

  const connState = connected
    ? 'connected'
    : connecting
      ? 'connecting'
      : offline
        ? 'offline'
        : 'disconnected';
  const lampState = offline ? 'off' : simActive ? 'sim' : 'on';

  // Client load relative to the device's virtual-client capacity (max_stas
  // per radio × radios); at least one segment lights for any client.
  const radios = Array.isArray(d.radios) ? d.radios.length : 0;
  const capacity = Math.max(1, (d.max_stas || 10) * Math.max(1, radios));
  const pct = connected && count > 0 ? Math.min(1, count / capacity) : 0;
  const filled = pct <= 0 ? 0 : Math.max(1, Math.min(10, Math.round(pct * 10)));

  const label = d.host || d.name || d.id;
  const titleLines = [
    d.name ? `${d.name} · ${label}` : label,
    `${t('ch_clients_label')}: ${count}`,
    `${t('ch_last_status')}: ${statusText}`,
  ];
  if (info && !offline) {
    const model = info.board?.model;
    const version = info.board?.release?.version;
    const hw = [model, version].filter(Boolean).join(' · ');
    if (hw) titleLines.push(hw);
    const cpu = info.temperatures?.cpu;
    if (typeof cpu === 'number' && Number.isFinite(cpu)) {
      titleLines.push(`${t('temperature')}: ${cpu.toFixed(0)}°C`);
    }
  }
  const title = titleLines.join('\n');

  const classes = ['channel'];
  if (inScope) classes.push('channel--in');
  else if (soloDimmed) classes.push('channel--dim');
  else classes.push('channel--closed');
  if (offline) classes.push('channel--offline');
  if (!connected && !offline) classes.push('channel--disconnected');
  if (connecting) classes.push('channel--connecting');
  if (simActive) classes.push('channel--sim');
  if (isSolo) classes.push('channel--solo');
  if (capturing) classes.push('channel--capture');

  const toggleHint = inScope ? t('ch_remove_hint') : t('ch_add_hint');

  return (
    <article
      className={classes.join(' ')}
      data-channel={d.id}
      data-scope={inScope ? 'on' : 'off'}
      data-lamp={lampState}
      data-conn={connState}
      aria-label={`${label}, ${statusText}, ${t('ch_clients_label')} ${count}`}
      title={title}
      onMouseEnter={() => onLoadInfo(d)}
      onFocus={() => onLoadInfo(d)}
    >
      <div className="channel__head">
        <button
          type="button"
          className="channel__pick"
          onClick={() => onToggle(d.id)}
          aria-pressed={inScope}
          title={toggleHint}
        >
          <span className={`channel__lamp channel__lamp--${lampState}`} aria-hidden="true" />
          <span className="channel__ip mono">{label}</span>
        </button>
      </div>

      <div
        className="channel__meter"
        role="meter"
        aria-label={t('ch_clients_label')}
        aria-valuemin={0}
        aria-valuemax={10}
        aria-valuenow={filled}
      >
        {Array.from({ length: 10 }, (_, i) => (
          <i
            key={i}
            className={i < filled ? 'channel__seg channel__seg--on' : 'channel__seg'}
            style={i < filled ? { animationDelay: `${i * 32}ms` } : undefined}
          />
        ))}
      </div>

      <div className="channel__readout">
        {connected ? (
          <>
            <span className="channel__clients mono">{t('ch_clients', { count })}</span>
            <span className="channel__status">{statusText}</span>
          </>
        ) : (
          <>
            <span className={offline ? 'channel__status channel__status--off' : 'channel__status'}>
              {statusText}
            </span>
            {offline ? (
              // Offline channels are the only ones that offer 重试连接.
              <button
                type="button"
                className="channel__retry"
                onClick={() => onConnect(d.id)}
                disabled={connecting}
                aria-busy={connecting || undefined}
              >
                {t('ch_retry')}
              </button>
            ) : connecting ? null : (
              // Online but disconnected (e.g. after 断开): idle state with an
              // explicit Connect action — not "Connecting…" and not 重试连接.
              <button
                type="button"
                className="channel__retry channel__connect"
                onClick={() => onConnect(d.id)}
                title={t('ch_connect_hint')}
              >
                {t('ch_connect')}
              </button>
            )}
          </>
        )}
      </div>

      <div className="channel__actions">
        <button
          type="button"
          className="channel__act channel__act--solo"
          aria-pressed={isSolo}
          // A soloed device that goes offline must still be un-soloable:
          // restore is the only way back to the previous scope.
          disabled={offline && !isSolo}
          onClick={() => onSolo(d.id)}
          title={isSolo ? t('ch_restore') : t('ch_solo_hint')}
        >
          {t('ch_solo')}
        </button>
        <button
          type="button"
          className="channel__act"
          aria-pressed={inScope}
          onClick={() => onToggle(d.id)}
          title={toggleHint}
        >
          {inScope ? t('ch_off') : t('ch_on')}
        </button>
      </div>
    </article>
  );
}

function sameIdSet(a: readonly string[], b: readonly string[]): boolean {
  if (a.length !== b.length) return false;
  const set = new Set(b);
  return a.every((id) => set.has(id));
}

export default function ChannelStrip({ onNavigate }: ChannelStripProps): JSX.Element {
  const { t } = useI18n();
  const {
    fleet,
    scope,
    toggle,
    solo,
    selectAll,
    selectOnline,
    simRunning,
    clientCounts,
    connecting: deviceConnecting,
    loading,
    error,
    refresh,
  } = useFleet();
  const { message } = AntdApp.useApp();

  const [infos, setInfos] = useState<Record<string, SystemInfoData>>({});
  const infoRef = useRef<Record<string, SystemInfoData>>({});
  const loadingInfoRef = useRef<Set<string>>(new Set());
  // Local "button just clicked, awaiting the job" flag. The provider's
  // `connecting` map (from SSE `job` events) covers automatic/lifeline
  // connects too; the two are OR-ed for the channel display.
  const [retrying, setRetrying] = useState<Record<string, boolean>>({});
  const retryingRef = useRef<Set<string>>(new Set());
  // Collapse the card track like the bottom log bar keeps only its header:
  // scope controls stay reachable, the main panel gains the card height.
  const [open, setOpen] = useState(true);

  const devices = fleet.devices;
  const allIds = devices.map((d) => d.id);
  const onlineIds = devices.filter((d) => d.online || d.connected).map((d) => d.id);
  const allSelected = allIds.length > 0 && sameIdSet(scope.ids, allIds);
  const onlineSelected = !allSelected && onlineIds.length > 0 && sameIdSet(scope.ids, onlineIds);

  const loadInfo = useCallback((d: DeviceState) => {
    if (!d.connected || infoRef.current[d.id] || loadingInfoRef.current.has(d.id)) return;
    loadingInfoRef.current.add(d.id);
    apiGetSystemInfo(d.id)
      .then((info) => {
        infoRef.current = { ...infoRef.current, [d.id]: info };
        setInfos(infoRef.current);
      })
      .catch(() => {
        /* hover details are best-effort; the next hover retries */
      })
      .finally(() => {
        loadingInfoRef.current.delete(d.id);
      });
  }, []);

  const connectDevice = useCallback(
    async (id: string) => {
      if (retryingRef.current.has(id)) return;
      retryingRef.current.add(id);
      setRetrying((prev) => ({ ...prev, [id]: true }));
      try {
        await apiConnect(id);
      } catch (e) {
        message.error(e instanceof ApiError ? e.message : String(e));
        // The failure may mean the device went offline (or a stale probe still
        // says online): re-fetch so `online` and the lamp correct themselves
        // instead of keeping the pre-connect state.
        void refresh();
      } finally {
        retryingRef.current.delete(id);
        setRetrying((prev) => ({ ...prev, [id]: false }));
      }
    },
    [message, refresh]
  );

  let emptyText: string;
  if (loading) emptyText = t('shell_loading');
  else if (error) emptyText = t('shell_load_failed_short');
  else emptyText = t('ch_empty');

  return (
    <section
      className={open ? 'chstrip' : 'chstrip chstrip--collapsed'}
      aria-label={t('ch_strip_label')}
      data-chstrip-state={open ? 'open' : 'collapsed'}
    >
      <button
        type="button"
        className="chstrip__toggle"
        data-chstrip-toggle="1"
        aria-expanded={open}
        aria-controls="chstrip-scroll"
        title={open ? t('ch_collapse') : t('ch_expand')}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="chstrip__chevron" aria-hidden="true">
          {open ? <UpOutlined /> : <DownOutlined />}
        </span>
        {/* Visible content is what assistive tech announces first, so the
            action verb must live here — otherwise the collapsed name
            degrades to just the counts (the title attribute only covers the
            expanded, content-less state). */}
        <span className="sr-only">{open ? t('ch_collapse') : t('ch_expand')}</span>
        {/* The cards carry lamps/counts while open; the summary replaces them
            once hidden, mirroring how the log bar keeps its title + count. */}
        {!open ? (
          <span className="chstrip__summary">
            {loading
              ? t('shell_loading')
              : t('ch_strip_summary', { devices: devices.length, scoped: scope.ids.length })}
          </span>
        ) : null}
      </button>
      {/* Stays mounted so aria-controls resolves; hidden when collapsed. */}
      <div className="chstrip__scroll" id="chstrip-scroll" hidden={!open}>
        {devices.length === 0 ? <p className="chstrip__empty">{emptyText}</p> : null}
        {devices.map((d) => {
          const inScope = scope.ids.includes(d.id);
          // "Soloed" means there is a remembered scope to restore on the
          // second click; a plain single-device scope (e.g. 仅在线 with one
          // online device) is not a solo. Toggles clear the restore point, so
          // this can never latch onto an unrelated single-device scope.
          const isSolo =
            scope.restore !== null && scope.ids.length === 1 && scope.ids[0] === d.id;
          const soloDimmed =
            !inScope &&
            scope.restore !== null &&
            scope.ids.length === 1 &&
            scope.restore.includes(d.id);
          return (
            <Channel
              key={d.id}
              device={d}
              count={clientCounts[d.id] ?? 0}
              inScope={inScope}
              soloDimmed={soloDimmed}
              isSolo={isSolo}
              simRunning={Boolean(simRunning[d.id])}
              info={infos[d.id]}
              connecting={Boolean(deviceConnecting[d.id] || retrying[d.id])}
              onLoadInfo={loadInfo}
              onToggle={toggle}
              onSolo={solo}
              onConnect={(id) => void connectDevice(id)}
            />
          );
        })}
      </div>
      {/* Fixed right-end cluster: outside the scroll track, so 全部 / 仅在线 /
          ＋添加 stay visible no matter how many devices are in the fleet. */}
      <div className="chstrip__master" role="group" aria-label={t('ch_master_label')}>
        <button
          type="button"
          className={allSelected ? 'chstrip__master-btn is-active' : 'chstrip__master-btn'}
          aria-pressed={allSelected}
          disabled={allIds.length === 0}
          onClick={selectAll}
          title={t('scope_all_hint')}
        >
          {t('scope_all')}
        </button>
        <button
          type="button"
          className={onlineSelected ? 'chstrip__master-btn is-active' : 'chstrip__master-btn'}
          aria-pressed={onlineSelected}
          disabled={onlineIds.length === 0}
          onClick={selectOnline}
          title={t('scope_online_hint')}
        >
          {t('scope_online')}
        </button>
        <button
          type="button"
          className="chstrip__add"
          onClick={() => onNavigate('devices')}
          title={t('ch_add_device_hint')}
        >
          {t('ch_add')}
        </button>
      </div>
    </section>
  );
}
