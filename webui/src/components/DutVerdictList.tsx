import type { MonitorDutVerdict, MonitorReportResult } from '../fleet-api';

export interface DutVerdictLabels {
  passed: string;
  failed: string;
  inconclusive: string;
}

export function DutVerdictList({
  dutVerdicts,
  verdictLabel,
  labels,
}: {
  dutVerdicts: MonitorDutVerdict[];
  verdictLabel: (status: MonitorReportResult['verdict']) => string;
  labels: DutVerdictLabels;
}): JSX.Element {
  return (
    <div className="logs__dut-verdicts" data-logs-dut-verdicts="1">
      {dutVerdicts.map((dut) => (
        <span
          key={dut.device_id}
          data-logs-dut-verdict={dut.device_id}
          data-logs-dut-counts={dut.device_id}
        >
          {dut.device_name}: {verdictLabel(dut.status)}
          <span className="logs__dut-counts">
            {' · '}{dut.passed} {labels.passed}
            {' · '}{dut.failed} {labels.failed}
            {' · '}{dut.inconclusive} {labels.inconclusive}
          </span>
        </span>
      ))}
    </div>
  );
}
