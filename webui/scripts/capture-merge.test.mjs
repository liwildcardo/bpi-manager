/**
 * capture-merge assertions — no test runner dependency.
 *
 * Run from the repo root with:
 *   node webui/scripts/capture-merge.test.mjs
 * (also exposed as part of `npm run test:web`).
 *
 * Exercises the real `src/capture-merge.ts` (transpiled with the installed
 * TypeScript compiler): a `capture-stats` frame with channel 0 / absent /
 * empty bandwidth must keep the row's real channel and bandwidth.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'capture-merge.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const { hasRealChannel, mergeCaptureStatsRow } = module.exports;

const base = {
  iface: 'mon0',
  state: 'capturing',
  channel: 36,
  bandwidth: 'HT40',
  packets: 10,
  size_bytes: 1000,
};

// ── hasRealChannel ──
assert.equal(hasRealChannel({ channel: 36 }), true);
assert.equal(hasRealChannel({ channel: 1 }), true);
assert.equal(hasRealChannel({ channel: 0 }), false, 'channel 0 is the fallback, not authoritative');
assert.equal(hasRealChannel({ channel: undefined }), false);
assert.equal(hasRealChannel({}), false);

// ── full frame overrides channel/bandwidth and counters ──
assert.deepEqual(
  mergeCaptureStatsRow(base, {
    iface: 'mon0',
    state: 'capturing',
    channel: 149,
    bandwidth: '80MHz',
    packets: 20,
    size_bytes: 2000,
  }),
  {
    iface: 'mon0',
    state: 'capturing',
    channel: 149,
    packets: 20,
    size_bytes: 2000,
    bandwidth: '80MHz',
  }
);

// ── channel: 0 + bandwidth: "" (old backend run-missing fallback) keeps base ──
assert.deepEqual(
  mergeCaptureStatsRow(base, {
    iface: 'mon0',
    state: 'stopped',
    channel: 0,
    bandwidth: '',
    packets: 11,
    size_bytes: 1100,
  }),
  {
    iface: 'mon0',
    state: 'stopped',
    channel: 36,
    packets: 11,
    size_bytes: 1100,
    bandwidth: 'HT40',
  }
);

// ── absent channel/bandwidth (new backend run-missing) keeps base ──
assert.deepEqual(
  mergeCaptureStatsRow(base, {
    iface: 'mon0',
    state: 'stopped',
    packets: 12,
    size_bytes: 1200,
  }),
  {
    iface: 'mon0',
    state: 'stopped',
    channel: 36,
    packets: 12,
    size_bytes: 1200,
    bandwidth: 'HT40',
  }
);

// ── real channel with absent/empty bandwidth keeps the base bandwidth ──
assert.equal(
  mergeCaptureStatsRow(base, {
    iface: 'mon0',
    state: 'capturing',
    channel: 6,
    packets: 1,
    size_bytes: 2,
  }).bandwidth,
  'HT40'
);
assert.equal(
  mergeCaptureStatsRow(base, {
    iface: 'mon0',
    state: 'capturing',
    channel: 6,
    bandwidth: '',
    packets: 1,
    size_bytes: 2,
  }).bandwidth,
  'HT40'
);
assert.equal(
  mergeCaptureStatsRow(base, {
    iface: 'mon0',
    state: 'capturing',
    channel: 6,
    bandwidth: 'HT20',
    packets: 1,
    size_bytes: 2,
  }).channel,
  6
);

// ── no base row: a channel-0 frame still yields the 0 fallback, not NaN ──
assert.deepEqual(
  mergeCaptureStatsRow(undefined, {
    iface: 'mon1',
    state: 'stopped',
    channel: 0,
    bandwidth: '',
    packets: 0,
    size_bytes: 0,
  }),
  {
    iface: 'mon1',
    state: 'stopped',
    channel: 0,
    packets: 0,
    size_bytes: 0,
    bandwidth: undefined,
  }
);

console.log('capture-merge: all assertions passed');
