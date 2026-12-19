/**
 * Channel strip — the K1 "channel console": the one and only control surface
 * for the global device scope. Rendered once above every functional page.
 *
 * Each channel (fixed 148px, horizontally scrollable) shows:
 *   lamp (grey offline / amber simulating / green online) + monospace IP,
 *   a 10-segment client-load meter, two readout lines (clients, state) and
 *   the 独奏 / 关闭 buttons. Closed channels are dashed grey; channels hidden
 *   by a solo are dimmed but not extinguished. Offline channels cannot be
 *   soloed and show 重试连接 in the readout area. Hovering a channel shows its
 *   name, client count, last state and — once fetched lazily on hover — the
 *   model / system version / CPU temperature.
 *
 * The master controls (全部 / 仅在线) and ＋添加 sit at the right edge.
 * Scope mutations all go through `useFleet()` (POST /api/fleet/scope).
 */

import { useCallback, useRef, useState } from 'react';
import { App as AntdApp } from 'antd';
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
  retrying: boolean;
  onLoadInfo: (device: DeviceState) => void;
  onToggle: (id: string) => void;
  onSolo: (id: string) => void;
  onRetry: (id: string) => void;
}

function Channel({
  device: d,
  count,
  inScope,
  soloDimmed,
  isSolo,
  simRunning,
  info,
  retrying,
  onLoadInfo,
  onToggle,
  onSolo,
  onRetry,
}: ChannelProps): JSX.Element {
  const { t } = useI18n();
  const connected = Boolean(d.connected);
  const offline = !(d.online || connected);
  const capturing = (d.captures ?? []).length > 0;

  // State text doubles as the text/shape redundancy for the lamp.
  let statusText: string;
  if (offline) statusText = t('ch_offline');
  else if (simRunning) statusText = t('ch_sim_running');
  else if (capturing) statusText = t('ch_capturing');
  else if (connected) statusText = t('ch_idle');
  else statusText = t('ch_connecting');

  const lampState = offline ? 'off' : simRunning ? 'sim' : 'on';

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
  if (simRunning && !offline) classes.push('channel--sim');
  if (isSolo) classes.push('channel--solo');
  if (capturing) classes.push('channel--capture');

  const toggleHint = inScope ? t('ch_remove_hint') : t('ch_add_hint');

  return (
    <article
      className={classes.join(' ')}
      data-channel={d.id}
      data-scope={inScope ? 'on' : 'off'}
      data-lamp={lampState}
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
            <button
              type="button"
              className="channel__retry"
              onClick={() => onRetry(d.id)}
              disabled={retrying}
              aria-busy={retrying || undefined}
            >
              {t('ch_retry')}
            </button>
          </>
        )}
      </div>

      <div className="channel__actions">
        <button
          type="button"
          className="channel__act channel__act--solo"
          aria-pressed={isSolo}
          disabled={offline}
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
  const { fleet, scope, toggle, solo, selectAll, selectOnline, simRunning, clientCounts } = useFleet();
  const { message } = AntdApp.useApp();

  const [infos, setInfos] = useState<Record<string, SystemInfoData>>({});
  const infoRef = useRef<Record<string, SystemInfoData>>({});
  const loadingInfoRef = useRef<Set<string>>(new Set());
  const [retrying, setRetrying] = useState<Record<string, boolean>>({});
  const retryingRef = useRef<Set<string>>(new Set());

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

  const retryConnect = useCallback(
    async (id: string) => {
      if (retryingRef.current.has(id)) return;
      retryingRef.current.add(id);
      setRetrying((prev) => ({ ...prev, [id]: true }));
      try {
        await apiConnect(id);
      } catch (e) {
        message.error(e instanceof ApiError ? e.message : String(e));
      } finally {
        retryingRef.current.delete(id);
        setRetrying((prev) => ({ ...prev, [id]: false }));
      }
    },
    [message]
  );

  return (
    <section className="chstrip" aria-label={t('ch_strip_label')}>
      <div className="chstrip__scroll">
        {devices.length === 0 ? <p className="chstrip__empty">{t('ch_empty')}</p> : null}
        {devices.map((d) => {
          const inScope = scope.ids.includes(d.id);
          // "Soloed" means there is a remembered scope to restore on the
          // second click; a plain single-device scope (e.g. 仅在线 with one
          // online device) is not a solo.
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
              retrying={Boolean(retrying[d.id])}
              onLoadInfo={loadInfo}
              onToggle={toggle}
              onSolo={solo}
              onRetry={(id) => void retryConnect(id)}
            />
          );
        })}
        <button
          type="button"
          className="chstrip__add"
          onClick={() => onNavigate('devices')}
          title={t('ch_add_device_hint')}
        >
          {t('ch_add')}
        </button>
      </div>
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
      </div>
    </section>
  );
}
