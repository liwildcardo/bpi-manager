import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const translations = readFileSync(join(here, '..', 'src', 'i18n', 'translations.ts'), 'utf8');
assert.match(translations, /聚合全部有精确归属的挂载/);
assert.match(translations, /展示所选本地范围内所有有精确归属的挂载/);
assert.doesNotMatch(translations, /使用最近 30 天与各挂载区间的交集/);
assert.match(translations, /Aggregates all exact-attribution mounts/);
assert.match(translations, /Shows every exact-attribution mount in your local range/);
assert.doesNotMatch(translations, /Uses the last 30 days intersected with each mount/);
assert.match(translations, /生成白色主题 HTML 图表报告和 UTF-8 Markdown 证据文件/);
assert.match(translations, /Generate Report/);
assert.doesNotMatch(translations, /生成 Markdown 报告/);
const source = readFileSync(join(here, '..', 'src', 'monitor-report.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const {
  initialCustomRange,
  parseLocalInput,
  readMonitorReportResult,
} = module.exports;

const now = Date.UTC(2026, 11, 22, 12, 34, 56);
const range = initialCustomRange(now, 30);
assert.equal(parseLocalInput(range.from), Math.floor(now / 1000) - 1800);
assert.equal(parseLocalInput(range.to), Math.floor(now / 1000));
assert.equal(parseLocalInput(''), null);
assert.equal(parseLocalInput('not-a-date'), null);

const valid = {
  path: 'D:\\reports\\fleet-monitor-report.md',
  html_path: 'D:\\reports\\fleet-monitor-report.html',
  mounts: 2,
  raw_samples: 10,
  rollup_rows: 3,
  attempts: 1,
  report_from: 100,
  report_to: 200,
  verdict: 'pass',
  passed_clients: 1,
  failed_clients: 0,
  inconclusive_clients: 0,
  dut_verdicts: [
    {
      device_id: 'dut-1',
      device_name: 'DUT-1',
      status: 'pass',
      passed: 1,
      failed: 0,
      inconclusive: 0,
    },
  ],
  readouts: [],
};
assert.deepEqual(readMonitorReportResult({ result: valid }, 'invalid'), valid);
assert.throws(() => readMonitorReportResult({ result: null }, 'invalid'), /invalid/);
assert.throws(
  () => readMonitorReportResult({ result: { ...valid, path: '' } }, 'invalid'),
  /invalid/
);
assert.throws(
  () => readMonitorReportResult({ result: { ...valid, attempts: -1 } }, 'invalid'),
  /invalid/
);
assert.throws(
  () => readMonitorReportResult({ result: { ...valid, verdict: 'unknown' } }, 'invalid'),
  /invalid/
);
assert.throws(
  () => readMonitorReportResult({ result: { ...valid, failed_clients: -1 } }, 'invalid'),
  /invalid/
);
assert.throws(
  () => readMonitorReportResult({ result: { ...valid, dut_verdicts: [{}] } }, 'invalid'),
  /invalid/
);
assert.throws(
  () => readMonitorReportResult({ result: { ...valid, html_path: '' } }, 'invalid'),
  /invalid/
);

console.log('monitor report helpers: all assertions passed');
