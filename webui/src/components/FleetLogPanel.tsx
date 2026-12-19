/**
 * Bottom fleet log console: one device-tagged monospace tape at the foot of
 * the main column.
 *
 * Default filter is "follow scope" (scope.ids from the channel strip); the
 * header select or clicking a device tag switches to a manual filter
 * (`all` or one device) — clicking the same tag again returns to the scope
 * filter. Global lines (no device_id) are always shown under the scope filter.
 * The buffer itself lives in `FleetProvider` (so the overview page can read
 * the same recent events); it is capped there at 1000 lines.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { DownOutlined, UpOutlined } from '@ant-design/icons';
import { useFleet, type FleetLogItem } from '../fleet-context';
import { useI18n } from '../i18n';
import { formatLogTime } from '../format';

type LogFilter = 'scope' | 'all' | string;

export default function FleetLogPanel(): JSX.Element {
  const { t } = useI18n();
  const { logs, clearLogs, scope, fleet } = useFleet();
  const [open, setOpen] = useState(true);
  const [filter, setFilter] = useState<LogFilter>('scope');
  const bodyRef = useRef<HTMLDivElement>(null);

  const devices = fleet.devices;
  const deviceById = useMemo(() => new Map(devices.map((d) => [d.id, d])), [devices]);

  // A per-device filter whose device disappeared falls back to the scope view.
  const effectiveFilter: LogFilter =
    filter === 'scope' || filter === 'all' || deviceById.has(filter) ? filter : 'scope';
  const scopeSet = useMemo(() => new Set(scope.ids), [scope.ids]);

  const visibleLogs = useMemo<FleetLogItem[]>(() => {
    if (effectiveFilter === 'all') return logs;
    if (effectiveFilter === 'scope') {
      return logs.filter((log) => !log.device_id || scopeSet.has(log.device_id));
    }
    return logs.filter((log) => log.device_id === effectiveFilter);
  }, [logs, effectiveFilter, scopeSet]);

  // Auto-scroll to the newest line while open.
  useEffect(() => {
    const el = bodyRef.current;
    if (el && open) el.scrollTop = el.scrollHeight;
  }, [visibleLogs, open]);

  const tagLabel = (deviceId?: string): string => {
    if (!deviceId) return t('flog_global');
    const d = deviceById.get(deviceId);
    return d?.name || d?.host || deviceId.slice(0, 8);
  };

  const toggleDeviceFilter = (deviceId: string) => {
    setFilter((prev) => (prev === deviceId ? 'scope' : deviceId));
  };

  const total = logs.length;
  const shown = visibleLogs.length;
  const countText = shown === total ? `(${total})` : `(${shown}/${total})`;

  return (
    <footer className="flog">
      <div className="flog__bar">
        <button
          type="button"
          className="flog__toggle"
          aria-expanded={open}
          aria-controls="fleet-log-body"
          onClick={() => setOpen((v) => !v)}
        >
          <span className="flog__title">{t('logs_title')}</span>
          <span className="flog__count mono">{countText}</span>
          <span className="flog__chevron" aria-hidden="true">
            {open ? <UpOutlined /> : <DownOutlined />}
          </span>
        </button>
        <div className="flog__tools">
          <select
            className="flog__select"
            aria-label={t('flog_filter_label')}
            value={effectiveFilter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="scope">{t('flog_filter_scope')}</option>
            <option value="all">{t('flog_filter_all')}</option>
            {devices.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name || d.host}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="flog__clear"
            onClick={clearLogs}
            disabled={logs.length === 0}
          >
            {t('flog_clear')}
          </button>
        </div>
      </div>
      {/* Stays mounted so aria-controls always resolves; hidden when collapsed. */}
      <div ref={bodyRef} id="fleet-log-body" className="flog__body" hidden={!open}>
        {visibleLogs.length === 0 ? (
          <div className="flog__empty">{t('flog_empty')}</div>
        ) : (
          visibleLogs.map((log) => (
            <div key={log.id} className={`flog__line flog__line--${log.level.toLowerCase()}`}>
              <span className="flog__time mono">{formatLogTime(log.ts)}</span>
              <span className="flog__level">{log.level}</span>
              <button
                type="button"
                className="flog__tag"
                disabled={!log.device_id}
                aria-pressed={Boolean(log.device_id) && effectiveFilter === log.device_id}
                title={
                  log.device_id
                    ? `${deviceById.get(log.device_id)?.host ?? log.device_id} — ${t('flog_filter_device')}`
                    : undefined
                }
                onClick={() => log.device_id && toggleDeviceFilter(log.device_id)}
              >
                {tagLabel(log.device_id)}
              </button>
              <span className="flog__text">{log.text}</span>
            </div>
          ))
        )}
      </div>
    </footer>
  );
}
