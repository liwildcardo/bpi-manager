/**
 * Scope reducer assertions — no test runner dependency.
 *
 * Run from `webui/` with: `node scripts/scope-reducers.test.mjs`
 * (also exposed as `npm run test:scope`). The real `src/scope.ts` is
 * transpiled with the already-installed TypeScript compiler and its CommonJS
 * exports are exercised directly, so these assertions run against the shipped
 * reducer code, not a copy.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'scope.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const { emptyScope, pruneScope, selectAll, selectOnline, soloDevice, toggleDevice } =
  module.exports;

const state = (ids, restore = null) => ({ ids, restore });

// solo d1 from a multi-device scope remembers the original scope.
let s = soloDevice(state(['d1', 'd2', 'd3']), 'd1');
assert.deepEqual(s, { ids: ['d1'], restore: ['d1', 'd2', 'd3'] });

// Switching the solo target keeps that original restore point (used to become
// [d1] and lose d2/d3).
s = soloDevice(s, 'd2');
assert.deepEqual(s, { ids: ['d2'], restore: ['d1', 'd2', 'd3'] });
s = soloDevice(s, 'd3');
assert.deepEqual(s, { ids: ['d3'], restore: ['d1', 'd2', 'd3'] });

// Clicking solo on the already-sole device restores the original full scope.
assert.deepEqual(soloDevice(s, 'd3'), { ids: ['d1', 'd2', 'd3'], restore: null });

// A scope that merely happens to have one device is not "soloed": capture it.
s = soloDevice(state(['d1']), 'd2');
assert.deepEqual(s, { ids: ['d2'], restore: ['d1'] });
assert.deepEqual(soloDevice(s, 'd2'), { ids: ['d1'], restore: null });

// Empty remembered scopes are real values.
s = soloDevice(state([]), 'd1');
assert.deepEqual(s, { ids: ['d1'], restore: [] });
assert.deepEqual(soloDevice(s, 'd1'), { ids: [], restore: null });
// Already soloed from an empty scope: switching targets keeps restore [].
s = soloDevice(soloDevice(state([]), 'd1'), 'd2');
assert.deepEqual(s, { ids: ['d2'], restore: [] });
assert.deepEqual(soloDevice(s, 'd2'), { ids: [], restore: null });

// Toggle still clears any remembered solo restore (no false solo state).
assert.deepEqual(toggleDevice(state(['d1'], ['d1', 'd2']), 'd2'), {
  ids: ['d1', 'd2'],
  restore: null,
});
assert.deepEqual(toggleDevice(state(['d1', 'd2'], ['d1', 'd2']), 'd1'), {
  ids: ['d2'],
  restore: null,
});
assert.deepEqual(toggleDevice(emptyScope, 'd1'), { ids: ['d1'], restore: null });

// prune keeps only existing ids in both lists; select* clear restore.
assert.deepEqual(pruneScope(state(['d1', 'd2'], ['d1', 'd2', 'd3']), ['d2']), {
  ids: ['d2'],
  restore: ['d2'],
});
assert.deepEqual(selectAll(state(['d1'], ['d1']), ['d1', 'd2']), {
  ids: ['d1', 'd2'],
  restore: null,
});
assert.deepEqual(selectOnline(state(['d1'], ['d1']), ['d2']), {
  ids: ['d2'],
  restore: null,
});

console.log('scope reducers: all assertions passed');
