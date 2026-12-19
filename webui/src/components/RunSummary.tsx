/**
 * Per-device result banner for scope actions (`runAcross` fan-out, Task 10).
 *
 * Shown at the top of the Wireless / Wired page after an action: always
 * `成功 n / 失败 m`, plus one line per failed device with the backend error so
 * a partial scope failure is never silent. Dismissible; the pages also clear
 * it on the next action and on scope changes.
 */

import type { RunResult } from '../fleet-run';
import { useI18n } from '../i18n';

export interface RunSummaryProps {
  results: RunResult<unknown>[];
  labelFor: (deviceId: string) => string;
  onDismiss: () => void;
}

export default function RunSummary({
  results,
  labelFor,
  onDismiss,
}: RunSummaryProps): JSX.Element | null {
  const { t } = useI18n();
  if (results.length === 0) return null;

  const ok = results.filter((r) => r.ok).length;
  const failed = results.filter((r) => !r.ok);
  const allOk = failed.length === 0;

  return (
    <div
      className={allOk ? 'runsum runsum--ok' : 'runsum runsum--bad'}
      role={allOk ? 'status' : 'alert'}
      data-run-summary="1"
      data-run-ok={ok}
      data-run-failed={failed.length}
    >
      <span className="runsum__count mono">{t('run_summary', { ok, failed: failed.length })}</span>
      {failed.length > 0 ? (
        <>
          <span className="runsum__label">{t('run_failed_devices')}</span>
          <ul className="runsum__list">
            {failed.map((result) => (
              <li key={result.id} className="runsum__item" data-run-failed-device={result.id}>
                <span className="runsum__device">{labelFor(result.id)}</span>
                <span className="runsum__error">{result.error || t('run_unknown_error')}</span>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      <button
        type="button"
        className="runsum__close"
        onClick={onDismiss}
        aria-label={t('run_dismiss')}
        title={t('run_dismiss')}
      >
        ×
      </button>
    </div>
  );
}
