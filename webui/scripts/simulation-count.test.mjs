/**
 * simulation-count assertions — no test runner dependency.
 *
 * Run from the repo root:   node webui/scripts/simulation-count.test.mjs
 * (also part of `npm run test:web`).
 *
 * Exercises the real `src/simulation-count.ts` (transpiled with the installed
 * TypeScript compiler). Regression: a device with wireless VIFs that has not
 * run a simulation yet showed "0 clients" because the hydration GET
 * ({running:false, rows:[]}) was taken as the client count.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'simulation-count.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const { clientCountFor } = module.exports;

const idle = { rows: [], running: false, availableClients: 5 };

// THE REPORTED BUG: idle device with 5 wireless clients must show 5, not 0.
assert.equal(clientCountFor(idle), 5);
assert.equal(clientCountFor({ ...idle, availableClients: 0 }), 0);

// Live simulation rows win over everything.
assert.equal(clientCountFor({ ...idle, rows: [{}, {}], running: true }), 2);

// A failed start has no client count -> dash.
assert.equal(
  clientCountFor({ ...idle, outcome: { state: 'error', result: null } }),
  null
);

// A just-started run whose progress has not arrived yet: started + queued.
assert.equal(
  clientCountFor({
    ...idle,
    outcome: { state: 'done', result: { started: 3, queued: 1 } },
  }),
  4
);

// A run whose rows are all gone shows 0 — never the old start count / availability.
assert.equal(clientCountFor({ ...idle, running: true }), 0);
assert.equal(clientCountFor({ ...idle, lastKind: 'success' }), 0);

// Non-finite numbers in the result count as zero (defensive).
assert.equal(
  clientCountFor({
    ...idle,
    outcome: { state: 'done', result: { started: Number.NaN, queued: undefined } },
  }),
  0
);

console.log('simulation count: all assertions passed');
