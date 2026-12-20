/**
 * fleet-run assertions — no test runner dependency.
 *
 * Run from the repo root with:
 *   node webui/scripts/fleet-run.test.mjs
 * (also exposed as part of `npm run test:web`).
 *
 * Exercises the real `src/fleet-run.ts` (transpiled with the installed
 * TypeScript compiler) — batching, request order, partial failures and the
 * error-text helper.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'fleet-run.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const { runAcross, runErrorText } = module.exports;

// ── runErrorText ──
assert.equal(runErrorText(new Error('boom')), 'boom');
assert.equal(runErrorText('plain'), 'plain');
assert.equal(runErrorText({ message: 'from object' }), 'from object');
assert.equal(runErrorText({ error: 'x' }), '{"error":"x"}');
assert.equal(runErrorText(42), '42');
assert.equal(runErrorText(null), 'null');
assert.equal(typeof runErrorText(Object.assign(new Error(''), { name: 'Named' })), 'string');

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// ── empty input ──
let called = 0;
const empty = await runAcross([], async () => {
  called += 1;
  return 1;
});
assert.deepEqual(empty, []);
assert.equal(called, 0, 'fn is never called for an empty id list');

// ── batching, call order and result order ──
const calls = [];
let active = 0;
let maxActive = 0;
const batchLog = [];
const ids = ['a', 'b', 'c', 'd', 'e'];
const batched = await runAcross(
  ids,
  async (id) => {
    calls.push(id);
    active += 1;
    maxActive = Math.max(maxActive, active);
    batchLog.push(id);
    // Resolve out of order inside a batch: 'a' is slower than 'b'.
    await delay(id === 'a' || id === 'd' ? 20 : 5);
    active -= 1;
    return `value:${id}`;
  },
  2
);
assert.equal(maxActive, 2, 'concurrency limit respected');
assert.deepEqual(calls, ['a', 'b', 'c', 'd', 'e'], 'ids are dispatched in order');
assert.deepEqual(
  batched.map((r) => [r.id, r.ok, r.value]),
  [
    ['a', true, 'value:a'],
    ['b', true, 'value:b'],
    ['c', true, 'value:c'],
    ['d', true, 'value:d'],
    ['e', true, 'value:e'],
  ],
  'results mirror the request order even when calls settle out of order'
);
assert.deepEqual(batchLog, ['a', 'b', 'c', 'd', 'e']);

// A batch completes before the next one starts (no cross-batch overlap).
let inFlight = 0;
let overlapped = false;
let previousBatchDone = true;
const batchMembers = [];
await runAcross(
  ['1', '2', '3', '4', '5'],
  async (id) => {
    inFlight += 1;
    if (inFlight > 2) overlapped = true;
    await delay(5);
    batchMembers.push(id);
    inFlight -= 1;
    if (id === '2') previousBatchDone = batchMembers.length === 2;
    return id;
  },
  2
);
assert.equal(overlapped, false, 'never more than `concurrency` calls in flight');
assert.equal(previousBatchDone, true, 'second batch starts only after the first settles');

// ── partial failure: sync throw + rejected promise + object rejection ──
const attempted = [];
const partial = await runAcross(
  ['ok1', 'sync-throw', 'reject', 'ok2', 'object-reject'],
  async (id) => {
    attempted.push(id);
    if (id === 'sync-throw') throw new Error('sync boom');
    if (id === 'reject') {
      await delay(1);
      throw new Error('async boom');
    }
    if (id === 'object-reject') {
      // Reject with a non-Error carrying a message.
      return Promise.reject({ message: 'object boom' });
    }
    return { id };
  },
  2
);
assert.deepEqual(attempted, ['ok1', 'sync-throw', 'reject', 'ok2', 'object-reject']);
assert.equal(partial.length, 5);
assert.deepEqual(partial.map((r) => r.id), ['ok1', 'sync-throw', 'reject', 'ok2', 'object-reject']);
assert.deepEqual(partial[0], { id: 'ok1', ok: true, value: { id: 'ok1' } });
assert.deepEqual(partial[1], { id: 'sync-throw', ok: false, error: 'sync boom' });
assert.deepEqual(partial[2], { id: 'reject', ok: false, error: 'async boom' });
assert.deepEqual(partial[3], { id: 'ok2', ok: true, value: { id: 'ok2' } });
assert.deepEqual(partial[4], { id: 'object-reject', ok: false, error: 'object boom' });

// A failure in the first batch never stops the remaining batches.
const remaining = await runAcross(
  ['x', 'y', 'z'],
  async (id) => {
    if (id === 'x') throw new Error('first fails');
    return id.toUpperCase();
  },
  1
);
assert.deepEqual(remaining, [
  { id: 'x', ok: false, error: 'first fails' },
  { id: 'y', ok: true, value: 'Y' },
  { id: 'z', ok: true, value: 'Z' },
]);

// Concurrency normalization: 0 → 1; non-finite → default 4.
let maxZero = 0;
let activeZero = 0;
await runAcross(
  ['a', 'b', 'c'],
  async () => {
    activeZero += 1;
    maxZero = Math.max(maxZero, activeZero);
    await delay(2);
    activeZero -= 1;
  },
  0
);
assert.equal(maxZero, 1, 'concurrency 0 is clamped to 1');
let maxDefault = 0;
let activeDefault = 0;
await runAcross(
  ['a', 'b', 'c', 'd', 'e', 'f'],
  async () => {
    activeDefault += 1;
    maxDefault = Math.max(maxDefault, activeDefault);
    await delay(5);
    activeDefault -= 1;
  },
  Number.NaN
);
assert.equal(maxDefault, 4, 'non-finite concurrency falls back to 4');

console.log('fleet-run: all assertions passed');
