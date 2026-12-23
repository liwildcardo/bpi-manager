import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import * as jsxRuntime from 'react/jsx-runtime';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'components', 'DutVerdictList.tsx'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2020,
    jsx: ts.JsxEmit.ReactJSX,
  },
});
const module = { exports: {} };
const require = (name) => {
  if (name === 'react/jsx-runtime') return jsxRuntime;
  throw new Error(`unexpected import: ${name}`);
};
new Function('require', 'exports', 'module', outputText)(require, module.exports, module);
const { DutVerdictList } = module.exports;
const verdictLabel = (status) => ({ pass: 'Pass', fail: 'Fail', inconclusive: 'Inconclusive' })[status];
const html = renderToStaticMarkup(
  React.createElement(DutVerdictList, {
    verdictLabel,
    labels: { passed: 'passed', failed: 'failed', inconclusive: 'inconclusive' },
    dutVerdicts: [
      { device_id: 'dut-a', device_name: 'DUT-A', status: 'pass', passed: 1, failed: 0, inconclusive: 0 },
      { device_id: 'dut-b', device_name: 'DUT-B', status: 'fail', passed: 0, failed: 1, inconclusive: 2 },
    ],
  })
);
assert.match(html, /data-logs-dut-counts="dut-a"/);
assert.match(html, /DUT-A: Pass/);
assert.match(html, /1 passed/);
assert.match(html, /0 failed/);
assert.match(html, /DUT-B: Fail/);
assert.match(html, /1 failed/);
assert.match(html, /2 inconclusive/);
console.log('DUT verdict list: all assertions passed');
