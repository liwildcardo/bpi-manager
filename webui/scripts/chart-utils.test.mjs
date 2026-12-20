/**
 * chart-utils assertions — no test runner dependency.
 *
 * Run from the repo root with:
 *   node webui/scripts/chart-utils.test.mjs
 * (also exposed as part of `npm run test:web`).
 *
 * Covers the pure axis helpers (`niceDomain` / `axisTicks`) from the real
 * `src/components/charts/chart-utils.ts` plus the downsample/path utilities.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(
  join(here, '..', 'src', 'components', 'charts', 'chart-utils.ts'),
  'utf8'
);
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const {
  niceDomain,
  axisTicks,
  niceStep,
  formatTick,
  finiteOrNull,
  sortPoints,
  downsamplePoints,
  segmentPixels,
  linePath,
} = module.exports;

const close = (actual, expected, message) => {
  assert.ok(
    Math.abs(actual - expected) < 1e-9,
    `${message ?? 'value'}: expected ${expected}, got ${actual}`
  );
};

/** Float-safe tick comparison (avoids 0.01*3 vs 0.03 representation mismatches). */
const ticksClose = (actual, expected, message) => {
  assert.equal(actual.length, expected.length, `${message ?? 'ticks'} length`);
  actual.forEach((value, index) => close(value, expected[index], `${message ?? 'ticks'}[${index}]`));
};

// ── niceDomain ──
assert.deepEqual(niceDomain([0, 100], 4, 0, 100), [0, 100], 'pinned 0–100 %');
assert.deepEqual(niceDomain([0, 0.032], 4), [0, 0.04], 'small Mbps values round to 0.01 steps');
assert.deepEqual(niceDomain([14, 17], 4), [14, 17], 'already nice span is kept');
assert.deepEqual(niceDomain([14, 17], 4, 0), [0, 20], 'pinned min 0 expands to a nice max');
assert.deepEqual(niceDomain([-3, 7], 4), [-5, 7.5], 'negative + positive range steps by 2.5');
assert.deepEqual(niceDomain([], 4), [0, 1], 'empty input → [0, 1]');
assert.deepEqual(niceDomain([5], 4), [4.5, 5.5], 'single value gets padded');
assert.deepEqual(niceDomain([NaN, 10, Infinity], 4), [9, 11], 'non-finite values ignored');
// Result is always an ordered, finite domain.
for (const values of [[0, 0], [3.7], [-9, -2], [100000, 100001]]) {
  const [lo, hi] = niceDomain(values, 4);
  assert.ok(Number.isFinite(lo) && Number.isFinite(hi) && hi > lo, `ordered domain for ${values}`);
}

// ── axisTicks: ticks sit on the nice step and never overshoot the domain ──
assert.deepEqual(axisTicks(0, 100, 4), [0, 25, 50, 75, 100]);
assert.deepEqual(axisTicks(14, 17, 4), [14, 15, 16, 17]);
ticksClose(axisTicks(0, 0.04, 4), [0, 0.01, 0.02, 0.03, 0.04], '0–0.04 ticks');
assert.deepEqual(axisTicks(0, 20, 4), [0, 5, 10, 15, 20]);
// The exact top endpoint is appended when the last step falls clearly short.
ticksClose(axisTicks(0, 1.4, 4), [0, 0.5, 1, 1.4], 'append endpoint');
assert.deepEqual(axisTicks(0, 1.1, 4), [0, 0.5, 1], 'small leftover does not add a squeezed tick');
assert.deepEqual(axisTicks(0, 1, 3), [0, 0.5, 1]);
// Degenerate/invalid input stays safe.
assert.deepEqual(axisTicks(5, 5, 4), [5, 5]);
assert.deepEqual(axisTicks(NaN, 2, 4), [2]);
assert.deepEqual(axisTicks(0, Infinity, 4), [0]);

// Every generated tick is inside [lo, hi] and the count stays bounded.
for (const [lo, hi] of [
  [0, 1],
  [0, 100],
  [14, 17],
  [-4, 8],
  [0, 0.04],
]) {
  const ticks = axisTicks(lo, hi, 4);
  assert.ok(ticks.length >= 2 && ticks.length <= 17, `bounded tick count for ${lo}..${hi}`);
  assert.ok(ticks.every((v) => v >= lo - 1e-9 && v <= hi + 1e-9));
  for (let i = 1; i < ticks.length; i += 1) {
    assert.ok(ticks[i] > ticks[i - 1], 'strictly increasing ticks');
  }
}

// ── niceStep / formatTick ──
close(niceStep(100, 4), 25);
close(niceStep(1, 4), 0.25);
close(niceStep(0, 4), 1, 'non-positive span falls back to 1');
assert.equal(formatTick(1500), '1.5k');
assert.equal(formatTick(1000), '1k');
assert.equal(formatTick(12000), '12k');
assert.equal(formatTick(12.34), '12.3');
assert.equal(formatTick(0.5), '0.5');

// ── shared point helpers ──
assert.equal(finiteOrNull(1), 1);
assert.equal(finiteOrNull(NaN), null);
assert.equal(finiteOrNull(Infinity), null);
assert.equal(finiteOrNull(undefined), null);
assert.deepEqual(
  sortPoints([
    { x: 2, y: 5 },
    { x: NaN, y: 1 },
    { x: 1, y: Infinity },
  ]),
  [
    { x: 1, y: null },
    { x: 2, y: 5 },
  ]
);
// downsamplePoints averages non-null readings and keeps gaps as gaps.
const down = downsamplePoints(
  [
    { x: 1, y: 1 },
    { x: 2, y: 3 },
    { x: 3, y: null },
    { x: 4, y: 4 },
    { x: 5, y: 6 },
    { x: 6, y: 8 },
  ],
  2
);
assert.equal(down.length, 2);
assert.deepEqual(down[0], { x: 3, y: 2 });
assert.deepEqual(down[1], { x: 6, y: 6 });
// Null readings break the line into separate segments.
const segments = segmentPixels(
  [
    { x: 0, y: 1 },
    { x: 1, y: 2 },
    { x: 2, y: null },
    { x: 3, y: 3 },
  ],
  (x) => x * 10,
  (y) => y * 10
);
assert.deepEqual(segments, [
  [
    { x: 0, y: 10 },
    { x: 10, y: 20 },
  ],
  [{ x: 30, y: 30 }],
]);
assert.equal(linePath(segments), 'M0.00 10.00 L10.00 20.00 M30.00 30.00');

console.log('chart-utils: all assertions passed');
