/**
 * Bottom log console: a collapsible monospace tape at the foot of the
 * main column. The header is a real button (Enter/Space toggle,
 * aria-expanded); one line per event — tabular timestamp, level color,
 * text. Log text arrives already translated from the server.
 */

import { useEffect, useRef, useState } from 'react';
import { DownOutlined, UpOutlined } from '@ant-design/icons';
import type { LogItem } from '../App';
import { useI18n } from '../i18n';
import { formatLogTime } from '../format';

export default function LogPanel({ logs }: { logs: LogItem[] }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(true);
  const bodyRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to the newest entry.
  useEffect(() => {
    const el = bodyRef.current;
    if (el && open) el.scrollTop = el.scrollHeight;
  }, [logs, open]);

  return (
    <footer className="console">
      <button
        type="button"
        className="console__toggle"
        aria-expanded={open}
        aria-controls="log-body"
        onClick={() => setOpen((v) => !v)}
      >
        <span className="console__title">{t('logs_title')}</span>
        <span className="console__count">({logs.length})</span>
        <span className="console__chevron" aria-hidden="true">
          {open ? <UpOutlined /> : <DownOutlined />}
        </span>
      </button>
      {/* Stays mounted so aria-controls always resolves; hidden when closed. */}
      <div ref={bodyRef} id="log-body" className="console__body" hidden={!open}>
        {logs.map((log) => (
          <div key={log.id} className={`log-line log-line--${log.level.toLowerCase()}`}>
            <span className="log-line__time">{formatLogTime(log.ts)}</span>
            <span className="log-line__level">{log.level}</span>
            <span className="log-line__text">{log.text}</span>
          </div>
        ))}
      </div>
    </footer>
  );
}
