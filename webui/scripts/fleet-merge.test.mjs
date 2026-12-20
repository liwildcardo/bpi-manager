/**
 * fleet-merge assertions — no test runner dependency.
 *
 * Run from the repo root with:
 *   node webui/scripts/fleet-merge.test.mjs
 * (also exposed as part of `npm run test:web`).
 *
 * Exercises the real `src/fleet-merge.ts` (transpiled with the installed
 * TypeScript compiler): a poll response must not overwrite session fields that
 * a newer SSE `state` frame already patched, while inventory fields from the
 * response still refresh.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'fleet-merge.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const { mergeFleetSnapshot } = module.exports;

const device = (id, overrides = {}) => ({
  id,
  name: `name-${id}`,
  host: `10.0.0.${id.length}`,
  username: 'root',
  online: true,
  connected: false,
  device_id: id,
  vif_indices: {},
  radios: [],
  locks: { vif: false, wired: false, lan_ip: false },
  captures: [],
  ...overrides,
});

// ── unchanged version: the response replaces the whole device row ──
{
  const live = device('a', {
    connected: true,
    vif_indices: { radio0: [0] },
    radios: [{ name: 'radio0' }],
  });
  const server = device('a', { connected: false, vif_indices: {}, radios: [] });
  const out = mergeFleetSnapshot([live], [server], { a: 2 }, { a: 2 });
  assert.equal(out.length, 1);
  assert.equal(out[0], server, 'no state frame landed -> response snapshot wins');
  assert.equal(out[0].connected, false);
  assert.deepEqual(out[0].vif_indices, {});
}

// ── version changed while in flight: session fields stay live, inventory refreshes ──
{
  const live = device('a', {
    connected: true,
    online: true,
    name: 'old name',
    host: '10.0.0.9',
    username: 'old-user',
    vif_indices: { radio0: [0] },
    radios: [{ name: 'radio0' }],
    locks: { vif: true, wired: false, lan_ip: false },
    captures: [{ iface: 'mon0' }],
    language: 'zh',
  });
  const server = device('a', {
    connected: false,
    online: false,
    name: 'new name',
    host: '10.0.0.10',
    username: 'new-user',
    vif_indices: {},
    radios: [],
    locks: { vif: false, wired: false, lan_ip: false },
    captures: [],
    language: 'en',
  });
  const out = mergeFleetSnapshot([live], [server], { a: 3 }, { a: 4 });
  assert.equal(out.length, 1);
  const merged = out[0];
  // Inventory fields come from the GET response.
  assert.equal(merged.id, 'a');
  assert.equal(merged.name, 'new name');
  assert.equal(merged.host, '10.0.0.10');
  assert.equal(merged.username, 'new-user');
  assert.equal(merged.online, false);
  // Session fields patched by the newer SSE `state` frame survive.
  assert.equal(merged.connected, true);
  assert.deepEqual(merged.vif_indices, { radio0: [0] });
  assert.deepEqual(merged.radios, [{ name: 'radio0' }]);
  assert.deepEqual(merged.locks, { vif: true, wired: false, lan_ip: false });
  assert.deepEqual(merged.captures, [{ iface: 'mon0' }]);
  assert.equal(merged.language, 'zh');
  assert.equal(merged.device_id, 'a');
}

// ── mixed batch: only the device stamped after request start is protected ──
{
  const liveA = device('a', { connected: true, vif_indices: { radio0: [0, 1] } });
  const liveB = device('b', { connected: true, vif_indices: { radio0: [0] } });
  const serverA = device('a', { connected: false, online: false, name: 'A2', vif_indices: {} });
  const serverB = device('b', { connected: false, online: false, name: 'B2', vif_indices: {} });
  const out = mergeFleetSnapshot([liveA, liveB], [serverA, serverB], { a: 0, b: 5 }, { a: 1, b: 5 });
  assert.deepEqual(
    out.map((d) => [d.id, d.name, d.connected, Object.values(d.vif_indices).flat().length]),
    [
      ['a', 'A2', true, 2],
      ['b', 'B2', false, 0],
    ]
  );
  assert.equal(out[0].online, false, 'inventory online flag still refreshes for the protected row');
}

// ── no version entry at start, one stamped now -> protected ──
{
  const live = device('c', { connected: true });
  const server = device('c', { connected: false });
  const out = mergeFleetSnapshot([live], [server], {}, { c: 1 });
  assert.equal(out[0].connected, true);
}

// ── new device in the response is taken as-is (even if its version bumped) ──
{
  const live = device('a');
  const server = device('a');
  const added = device('new', { connected: false, online: false });
  const out = mergeFleetSnapshot([live], [server, added], { a: 1 }, { a: 1, new: 1 });
  assert.equal(out[1], added);
}

// ── devices removed from inventory disappear; protected devices not listed are dropped ──
{
  const liveA = device('a', { connected: true });
  const liveGone = device('gone', { connected: true });
  const serverA = device('a', { connected: false });
  const out = mergeFleetSnapshot([liveA, liveGone], [serverA], { a: 0, gone: 1 }, { a: 1, gone: 2 });
  assert.deepEqual(out.map((d) => d.id), ['a']);
  assert.equal(out[0].connected, true);
}

console.log('fleet-merge: all assertions passed');
