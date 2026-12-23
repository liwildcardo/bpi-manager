import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import * as jsxRuntime from 'react/jsx-runtime';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'components', 'ReportResultCard.tsx'), 'utf8');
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
  if (name === '../i18n') return { useI18n: () => ({
    t: (key, params) => key === 'logs_result_meta' ? `${params.devices} devices` : key,
    lang: 'en',
  }) };
  throw new Error(`unexpected import: ${name}`);
};
new Function('require', 'exports', 'module', outputText)(require, module.exports, module);
const { ReportResultCard } = module.exports;
const result = {
  path: 'D:\\reports\\evidence.md',
  html_path: 'D:\\reports\\report.html',
  mounts: 2,
  raw_samples: 20,
  rollup_rows: 0,
  attempts: 0,
  report_from: 100,
  report_to: 200,
  verdict: 'inconclusive',
  passed_clients: 0,
  failed_clients: 0,
  inconclusive_clients: 0,
  dut_verdicts: [],
  readouts: [
    { label: 'DUT 网关成功率', value: '99.4%' },
    { label: 'WAN 平均 RTT', value: '205 ms' },
    { label: 'DUT 平均丢包率', value: '0.57%' },
  ],
};
const html = renderToStaticMarkup(
  React.createElement(ReportResultCard, {
    result,
    modeLabel: '自定义时间段',
    rangeKind: 'custom',
    clientLabel: '全部',
    devices: 2,
    rangeText: '100-200',
    onOpenHtml: () => {},
    onCopyHtml: () => {},
    onCopyMarkdown: () => {},
  })
);
assert.match(html, /report\.html/);
assert.match(html, /data-logs-result-kind="custom"/);
assert.match(html, /evidence\.md/);
assert.match(html, /logs_open_html/);
assert.match(html, /logs_result_dut_success/);
assert.match(html, /logs_result_wan_rtt/);
assert.match(html, /logs_result_dut_loss/);
assert.match(html, /logs_result_mounts/);
assert.match(html, /logs_result_raw/);
assert.match(html, /2 devices/);
assert.doesNotMatch(html, /台设备/);
assert.doesNotMatch(html, /logs_result_verdict/);
assert.doesNotMatch(html, /logs_result_passed|logs_result_failed|logs_result_inconclusive/);
console.log('report result card: all assertions passed');
