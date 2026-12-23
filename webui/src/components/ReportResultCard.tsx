import type { MonitorReportResult } from '../fleet-api';
import { useI18n } from '../i18n';

export function ReportResultCard({
  result,
  modeLabel,
  rangeKind,
  clientLabel,
  devices,
  rangeText,
  onOpenHtml,
  onCopyHtml,
  onCopyMarkdown,
}: {
  result: MonitorReportResult;
  modeLabel: string;
  rangeKind: 'lifetime' | 'custom';
  clientLabel: string;
  devices: number;
  rangeText: string;
  onOpenHtml: () => void;
  onCopyHtml: () => void;
  onCopyMarkdown: () => void;
}): JSX.Element {
  const { t } = useI18n();
  const valueFor = (label: string) => result.readouts.find((item) => item.label === label)?.value ?? '—';
  const stats = [
    { key: 'online', label: t('logs_result_online'), value: valueFor('关联/DHCP 在线比例') },
    { key: 'dut-success', label: t('logs_result_dut_success'), value: valueFor('DUT 网关成功率') },
    { key: 'wan-success', label: t('logs_result_wan_success'), value: valueFor('WAN 公网成功率') },
    { key: 'dns-success', label: t('logs_result_dns_success'), value: valueFor('DNS 成功率') },
    { key: 'http-reachable', label: t('logs_result_http_reachable'), value: valueFor('HTTP 可达率') },
    { key: 'dut-rtt', label: t('logs_result_dut_rtt'), value: valueFor('DUT 平均 RTT') },
    { key: 'wan-rtt', label: t('logs_result_wan_rtt'), value: valueFor('WAN 平均 RTT') },
    { key: 'dut-loss', label: t('logs_result_dut_loss'), value: valueFor('DUT 平均丢包率') },
    { key: 'wan-loss', label: t('logs_result_wan_loss'), value: valueFor('WAN 平均丢包率') },
    { key: 'mounts', label: t('logs_result_mounts'), value: String(result.mounts) },
    { key: 'raw', label: t('logs_result_raw'), value: String(result.raw_samples) },
  ];
  return (
    <div className="logs__result" data-logs-result="1" data-logs-result-kind={rangeKind}>
      <div className="logs__result-about" data-logs-result-meta="1">
        {t('logs_result_meta', { mode: modeLabel, clients: clientLabel, devices, range: rangeText })}
      </div>
      <div className="logs__stats">
        {stats.map((stat) => (
          <div className="logs__stat" key={stat.key}>
            <span className="logs__stat-label">{stat.label}</span>
            <span className="logs__stat-value mono" data-logs-stat={stat.key}>
              {stat.value}
            </span>
          </div>
        ))}
      </div>
      <div className="logs__file" data-logs-file="html">
        <span className="logs__file-label">{t('logs_html_file')}</span>
        <code className="logs__path mono" data-logs-html-path={result.html_path}>
          {result.html_path}
        </code>
        <button type="button" onClick={onOpenHtml} data-logs-open-html="1">
          {t('logs_open_html')}
        </button>
        <button type="button" onClick={onCopyHtml} data-log-copy="html">
          {t('logs_copy_html')}
        </button>
      </div>
      <div className="logs__file" data-logs-file="markdown">
        <span className="logs__file-label">{t('logs_result_file')}</span>
        <code className="logs__path mono" data-logs-path={result.path}>
          {result.path}
        </code>
        <button type="button" onClick={onCopyMarkdown} data-log-copy="path">
          {t('logs_copy_markdown')}
        </button>
      </div>
    </div>
  );
}
