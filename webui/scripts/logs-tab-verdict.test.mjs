import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import * as jsxRuntime from 'react/jsx-runtime';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));

function loadCommonJs(relativePath, customRequire) {
  const source = readFileSync(join(here, '..', relativePath), 'utf8');
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2020,
      jsx: ts.JsxEmit.ReactJSX,
    },
  });
  const module = { exports: {} };
  new Function('require', 'exports', 'module', outputText)(customRequire, module.exports, module);
  return module.exports;
}

const translationsModule = loadCommonJs(join('src', 'i18n', 'translations.ts'), (name) => {
  throw new Error(`unexpected translations import: ${name}`);
});
const dutListModule = loadCommonJs(join('src', 'components', 'DutVerdictList.tsx'), (name) => {
  if (name === 'react/jsx-runtime') return jsxRuntime;
  throw new Error(`unexpected DutVerdictList import: ${name}`);
});

const outcome = {
  payload: { client_type: 'all' },
  result: {
    path: 'D:\\reports\\verdict.md',
    mounts: 2,
    raw_samples: 3,
    rollup_rows: 0,
    attempts: 0,
    report_from: 100,
    report_to: 200,
    verdict: 'pass',
    passed_clients: 1,
    failed_clients: 1,
    inconclusive_clients: 0,
    dut_verdicts: [
      { device_id: 'dut-a', device_name: 'DUT-A', status: 'pass', passed: 1, failed: 0, inconclusive: 0 },
      { device_id: 'dut-b', device_name: 'DUT-B', status: 'fail', passed: 0, failed: 1, inconclusive: 2 },
    ],
  },
  devices: 2,
  finishedAt: 1_700_000_000_000,
};

const Button = ({ children }) => React.createElement('button', { type: 'button' }, children);
const Input = () => React.createElement('input');
const Radio = () => React.createElement('span');
Radio.Group = ({ children }) => React.createElement('div', null, children);
Radio.Button = ({ children }) => React.createElement('button', null, children);
const Panel = ({ children }) => React.createElement('section', null, children);
const DeviceTag = ({ device }) => React.createElement('span', null, device.name);
const Icon = () => React.createElement('span');

for (const lang of ['zh', 'en']) {
  let stateCount = 0;
  const reactMock = {
    ...React,
    useState: (initial) => {
      stateCount += 1;
      if (stateCount === 7) return [outcome, () => {}];
      return React.useState(initial);
    },
  };
  const t = (key, args = {}) => {
    let text = translationsModule.translations[key]?.[lang] ?? key;
    for (const [name, value] of Object.entries(args)) text = text.replaceAll(`{${name}}`, String(value));
    return text;
  };
  const logsModule = loadCommonJs(join('src', 'components', 'LogsTab.tsx'), (name) => {
    if (name === 'react') return reactMock;
    if (name === 'react/jsx-runtime') return jsxRuntime;
    if (name === 'antd') return { Button, Input, Radio };
    if (name === '@ant-design/icons') return { CheckOutlined: Icon, CopyOutlined: Icon };
    if (name === '../fleet-api') return { apiMonitorReport: async () => ({}) };
    if (name === '../monitor-report') {
      return {
        formatDateTime: (value) => String(value),
        hasReportData: () => true,
        initialCustomRange: () => ({ from: '2026-12-23T11:00:00', to: '2026-12-23T12:00:00' }),
        parseLocalInput: () => 100,
        readMonitorReportResult: () => outcome.result,
      };
    }
    if (name === '../fleet-context') {
      return {
        useFleet: () => ({
          fleet: { devices: [{ id: 'dut-a' }, { id: 'dut-b' }] },
          scoped: [{ id: 'dut-a' }, { id: 'dut-b' }],
          toggle: () => {},
          loading: false,
          error: null,
          refresh: async () => {},
        }),
      };
    }
    if (name === '../fleet-run') return { runErrorText: String };
    if (name === '../i18n') return { useI18n: () => ({ t, lang }) };
    if (name === './DeviceTag') return { default: DeviceTag };
    if (name === './DutVerdictList') return { DutVerdictList: dutListModule.DutVerdictList };
    if (name === './Panel') return { default: Panel };
    throw new Error(`unexpected LogsTab import: ${name}`);
  });
  const html = renderToStaticMarkup(
    React.createElement(logsModule.default, { onNavigate: () => {} })
  );
  const blocks = [...html.matchAll(/<span[^>]*data-logs-dut-counts="([^"]+)"[^>]*>(.*?)<\/span>/g)];
  assert.equal(blocks.length, 2);
  const blockFor = (deviceId) => blocks.find((block) => block[1] === deviceId)?.[2] ?? '';
  const passed = t('logs_result_passed');
  const failed = t('logs_result_failed');
  const inconclusive = t('logs_result_inconclusive');
  assert.match(blockFor('dut-a'), new RegExp(`DUT-A: ${t('logs_verdict_pass')}`));
  assert.match(blockFor('dut-a'), new RegExp(`1 ${passed}`));
  assert.match(blockFor('dut-a'), new RegExp(`0 ${failed}`));
  assert.match(blockFor('dut-a'), new RegExp(`0 ${inconclusive}`));
  assert.match(blockFor('dut-b'), new RegExp(`DUT-B: ${t('logs_verdict_fail')}`));
  assert.match(blockFor('dut-b'), new RegExp(`1 ${failed}`));
  assert.match(blockFor('dut-b'), new RegExp(`2 ${inconclusive}`));
  assert.match(html, /data-logs-verdict="pass"/);
}
console.log('LogsTab DUT integration: all assertions passed');
