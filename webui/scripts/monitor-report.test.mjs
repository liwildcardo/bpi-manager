import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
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
  mounts: 2,
  raw_samples: 10,
  rollup_rows: 3,
  attempts: 1,
  report_from: 100,
  report_to: 200,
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

console.log('monitor report helpers: all assertions passed');
