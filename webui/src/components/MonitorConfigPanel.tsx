/**
 * Monitor settings form (Task 12 / design spec §5.6): probe targets (DUT, WAN,
 * DNS lookup domain, HTTP URL) + sampling interval.
 *
 * Values are loaded from `GET /api/monitor/config`; saving posts the full
 * config to `POST /api/monitor/config`, which persists it and applies it live
 * to the running sampler. `targets.dns` is a DOMAIN NAME resolved through the
 * router's default resolver (not a DNS server address) — the label says so.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntdApp, Button, Input, InputNumber } from 'antd';
import {
  apiGetMonitorConfig,
  apiSetMonitorConfig,
  type MonitorConfig,
  type MonitorTargets,
} from '../fleet-api';
import { useI18n } from '../i18n';
import { monitorErrorText } from '../monitor-data';
import Panel from './Panel';

interface ConfigDraft {
  interval_s: number | null;
  targets: MonitorTargets;
}

const TARGET_KEYS: (keyof MonitorTargets)[] = ['dut', 'wan', 'dns', 'http_url'];

function str(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

/** Tolerate a partial / unexpected payload and always return a full config. */
function normalizeConfig(raw: unknown): MonitorConfig {
  const obj = raw && typeof raw === 'object' ? (raw as Partial<MonitorConfig>) : {};
  const interval =
    typeof obj.interval_s === 'number' && Number.isFinite(obj.interval_s) && obj.interval_s >= 1
      ? obj.interval_s
      : 5;
  const targets =
    obj.targets && typeof obj.targets === 'object'
      ? (obj.targets as Partial<MonitorTargets>)
      : {};
  return {
    interval_s: interval,
    targets: {
      dut: str(targets.dut),
      wan: str(targets.wan),
      dns: str(targets.dns),
      http_url: str(targets.http_url),
    },
  };
}

function draftFromConfig(config: MonitorConfig): ConfigDraft {
  return { interval_s: config.interval_s, targets: { ...config.targets } };
}

function trimmedDraft(draft: ConfigDraft): { interval_s: number | null; targets: MonitorTargets } {
  const interval =
    typeof draft.interval_s === 'number' && Number.isFinite(draft.interval_s)
      ? draft.interval_s
      : null;
  return {
    interval_s: interval,
    targets: {
      dut: draft.targets.dut.trim(),
      wan: draft.targets.wan.trim(),
      dns: draft.targets.dns.trim(),
      http_url: draft.targets.http_url.trim(),
    },
  };
}

function sameConfig(
  config: MonitorConfig,
  draft: ConfigDraft
): boolean {
  const trimmed = trimmedDraft(draft);
  if (trimmed.interval_s !== config.interval_s) return false;
  return TARGET_KEYS.every((key) => trimmed.targets[key] === config.targets[key]);
}

export interface MonitorConfigPanelProps {
  /** Called with the saved config after a successful save (e.g. so the
   *  monitor chart can hide lines for probes that were just switched off). */
  onSaved?: (config: MonitorConfig) => void;
}

export default function MonitorConfigPanel({
  onSaved,
}: MonitorConfigPanelProps = {}): JSX.Element {
  const { t } = useI18n();
  const { message } = AntdApp.useApp();
  const [config, setConfig] = useState<MonitorConfig | null>(null);
  const [draft, setDraft] = useState<ConfigDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loadSeq = useRef(0);

  const load = useCallback(async () => {
    const seq = (loadSeq.current += 1);
    setLoading(true);
    setError(null);
    try {
      const next = normalizeConfig(await apiGetMonitorConfig());
      if (seq !== loadSeq.current) return;
      setConfig(next);
      setDraft(draftFromConfig(next));
    } catch (e: unknown) {
      if (seq !== loadSeq.current) return;
      setError(monitorErrorText(e));
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const intervalValid =
    !!draft && typeof draft.interval_s === 'number' && Number.isFinite(draft.interval_s) && draft.interval_s >= 1;
  const wanValid = !!draft && draft.targets.wan.trim().length > 0;
  const valid = intervalValid && wanValid;
  const dirty = useMemo(
    () => (config && draft ? !sameConfig(config, draft) : false),
    [config, draft]
  );

  const setTarget = (key: keyof MonitorTargets, value: string) => {
    setDraft((prev) => (prev ? { ...prev, targets: { ...prev.targets, [key]: value } } : prev));
  };

  const onSave = async () => {
    if (!draft || saving || loading) return;
    if (!intervalValid) {
      message.warning(t('mon_cfg_invalid_interval'));
      return;
    }
    if (!wanValid) {
      message.warning(t('mon_cfg_wan_required'));
      return;
    }
    const trimmed = trimmedDraft(draft);
    setSaving(true);
    setError(null);
    try {
      const saved = normalizeConfig(
        await apiSetMonitorConfig({
          interval_s: trimmed.interval_s as number,
          targets: trimmed.targets,
        })
      );
      setConfig(saved);
      setDraft(draftFromConfig(saved));
      onSaved?.(saved);
      message.success(t('mon_cfg_saved'));
    } catch (e: unknown) {
      const text = monitorErrorText(e);
      setError(text);
      message.error(t('mon_cfg_save_failed', { error: text }), 6);
    } finally {
      setSaving(false);
    }
  };

  const onReset = () => {
    if (!config) return;
    setDraft(draftFromConfig(config));
    setError(null);
  };

  let meta: JSX.Element | string;
  if (loading && !draft) meta = t('mon_cfg_loading');
  else if (dirty) meta = <span className="mon-cfg__dirty">{t('mon_cfg_unsaved')}</span>;
  else if (config) meta = t('mon_cfg_meta', { interval: config.interval_s });
  else meta = '—';

  return (
    <div className="mon-cfg" data-mon-cfg-panel="1">
      <Panel title={t('mon_cfg_title')} meta={meta}>
        {error ? (
          <div className="mon-cfg__error" role="alert" data-mon-cfg-error="1">
            <span>
              {config
                ? t('mon_cfg_save_failed', { error })
                : t('mon_cfg_load_failed', { error })}
            </span>
            {!config ? (
              <button
                type="button"
                className="btn-amber"
                onClick={() => void load()}
                data-mon-cfg-retry="1"
              >
                {t('mon_retry')}
              </button>
            ) : null}
          </div>
        ) : null}

        {loading && !draft ? (
          <p className="mon-cfg__loading" role="status">
            {t('mon_cfg_loading')}
          </p>
        ) : draft ? (
          <>
            <div className="mon-cfg__grid">
              <label className="mon-cfg__field">
                <span className="mon-cfg__label">{t('mon_cfg_dut')}</span>
                <Input
                  value={draft.targets.dut}
                  placeholder={t('mon_cfg_dut_placeholder')}
                  onChange={(event) => setTarget('dut', event.target.value)}
                  disabled={saving}
                  data-mon-cfg="target-dut"
                  aria-label={t('mon_cfg_dut')}
                />
              </label>
              <label className="mon-cfg__field">
                <span className="mon-cfg__label">{t('mon_cfg_wan')}</span>
                <Input
                  value={draft.targets.wan}
                  placeholder={t('mon_cfg_wan_placeholder')}
                  onChange={(event) => setTarget('wan', event.target.value)}
                  disabled={saving}
                  status={wanValid ? undefined : 'error'}
                  data-mon-cfg="target-wan"
                  aria-label={t('mon_cfg_wan')}
                />
              </label>
              <label className="mon-cfg__field">
                <span className="mon-cfg__label">{t('mon_cfg_dns')}</span>
                <Input
                  value={draft.targets.dns}
                  placeholder={t('mon_cfg_dns_placeholder')}
                  onChange={(event) => setTarget('dns', event.target.value)}
                  disabled={saving}
                  data-mon-cfg="target-dns"
                  aria-label={t('mon_cfg_dns')}
                />
              </label>
              <label className="mon-cfg__field">
                <span className="mon-cfg__label">{t('mon_cfg_http')}</span>
                <Input
                  value={draft.targets.http_url}
                  placeholder={t('mon_cfg_http_placeholder')}
                  onChange={(event) => setTarget('http_url', event.target.value)}
                  disabled={saving}
                  data-mon-cfg="target-http"
                  aria-label={t('mon_cfg_http')}
                />
              </label>
              <label className="mon-cfg__field mon-cfg__field--interval">
                <span className="mon-cfg__label">{t('mon_cfg_interval')}</span>
                <InputNumber
                  min={1}
                  step={1}
                  precision={0}
                  suffix="s"
                  value={draft.interval_s}
                  onChange={(value) =>
                    setDraft((prev) =>
                      prev
                        ? {
                            ...prev,
                            interval_s:
                              typeof value === 'number' && Number.isFinite(value) ? value : null,
                          }
                        : prev
                    )
                  }
                  disabled={saving}
                  status={intervalValid ? undefined : 'error'}
                  data-mon-cfg="interval"
                  aria-label={t('mon_cfg_interval')}
                />
              </label>
            </div>
            <div className="mon-cfg__actions">
              <span className="mon-cfg__hint">
                {t('mon_cfg_global_hint')}{' '}
                {!intervalValid
                  ? `· ${t('mon_cfg_invalid_interval')}`
                  : !wanValid
                    ? `· ${t('mon_cfg_wan_required')}`
                    : ''}
              </span>
              <Button
                onClick={onReset}
                disabled={saving || !dirty}
                data-mon-cfg="reset"
                data-action="mon-cfg-reset"
              >
                {t('mon_cfg_reset')}
              </Button>
              <Button
                type="primary"
                loading={saving}
                disabled={saving || loading || !valid}
                onClick={() => void onSave()}
                data-mon-cfg="save"
                data-action="mon-cfg-save"
              >
                {t('mon_cfg_save')}
              </Button>
            </div>
          </>
        ) : null}
      </Panel>
    </div>
  );
}
