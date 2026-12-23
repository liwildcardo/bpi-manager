/**
 * Monitor-data assertions — no test runner dependency.
 *
 * Run from the repo root with:
 *   node webui/scripts/monitor-data.test.mjs
 * (also exposed as part of `npm run test:web`).
 *
 * The real `src/monitor-data.ts` is transpiled with the installed TypeScript
 * compiler and its CommonJS exports are exercised directly, so these assertions
 * cover the shipped helpers (bytes/s → Mbps conversion, health, aggregate,
 * merge/window/cap and K3 lane points), not a copy.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const srcRoot = join(here, '..', 'src');

/** Transpile one TS module to CommonJS and evaluate it with mocked requires. */
function loadTs(relPath, mocks = {}) {
  const source = readFileSync(join(srcRoot, relPath), 'utf8');
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const module = { exports: {} };
  const localRequire = (spec) => {
    if (Object.prototype.hasOwnProperty.call(mocks, spec)) return mocks[spec];
    throw new Error(`unexpected require(${spec}) while loading ${relPath}`);
  };
  new Function('exports', 'module', 'require', outputText)(
    module.exports,
    module,
    localRequire
  );
  return module.exports;
}

const chartUtils = loadTs('components/charts/chart-utils.ts');
const md = loadTs('monitor-data.ts', {
  './components/charts/chart-utils': chartUtils,
});

const {
  MONITOR_WINDOW_S,
  MONITOR_MAX_ROWS_PER_CLIENT,
  BYTES_PER_SEC_TO_MBPS,
  bytesPerSecToMbps,
  throughputBytesPerSec,
  throughputMbps,
  directionMbps,
  linkState,
  dnsState,
  httpState,
  healthTone,
  worstHealthTone,
  summarizeHealth,
  aggregateMonitor,
  mergeMonitorSamples,
  pruneMonitorWindow,
  capMonitorRows,
  buildLanePoints,
  normalizeMonitorSample,
  monitorClientKey,
  buildClientRows,
  filterLiveClientSamples,
} = md;

const close = (actual, expected, message) => {
  assert.ok(
    Math.abs(actual - expected) < 1e-9,
    `${message ?? 'value'}: expected ${expected}, got ${actual}`
  );
};

const sample = (overrides = {}) => ({
  ts: 1000,
  device_id: 'd1',
  client_type: 'wireless',
  index: 0,
  iface: 'wlan0',
  mac: 'aa:bb:cc:dd:ee:00',
  state: 'online',
  tx_rate: 100,
  rx_rate: 100,
  rssi: -50,
  ip: '10.0.0.2',
  ping_dut_rtt: 5,
  ping_dut_loss: 0,
  ping_wan_rtt: 20,
  ping_wan_loss: 0,
  dns_ok: true,
  dns_ms: 10,
  http_code: 200,
  http_ms: 50,
  rx_bps: 0,
  tx_bps: 0,
  rx_bytes: 0,
  tx_bytes: 0,
  ...overrides,
});

// ── bytes/s → Mbps (backend `rx_bps` / `tx_bps` are BYTES per second) ──
close(BYTES_PER_SEC_TO_MBPS, 8 / 1_000_000, '8 / 1e6');
close(bytesPerSecToMbps(1_000_000), 8, '1 MB/s = 8 Mbps');
close(bytesPerSecToMbps(125_000), 1, '125 kB/s = 1 Mbps');
assert.equal(throughputBytesPerSec({ rx_bps: 1000, tx_bps: 2000 }), 3000);
assert.equal(throughputBytesPerSec({ rx_bps: null, tx_bps: null }), null);
assert.equal(throughputBytesPerSec({ rx_bps: 0, tx_bps: null }), 0);
close(throughputMbps({ rx_bps: 1000, tx_bps: 3000 }), 0.032, '4 kB/s = 0.032 Mbps');
assert.equal(throughputMbps({ rx_bps: null, tx_bps: null }), null);
close(directionMbps({ rx_bps: 1_000_000, tx_bps: 500_000 }, 'rx'), 8, 'rx Mbps');
close(directionMbps({ rx_bps: 1_000_000, tx_bps: 500_000 }, 'tx'), 4, 'tx Mbps');
assert.equal(directionMbps({ rx_bps: 1_000_000, tx_bps: null }, 'tx'), null);
// The conversion is not a 1e6 divisor on the raw bytes value: 125 kB/s = 1 Mbps.
assert.notEqual(throughputMbps({ rx_bps: 125_000, tx_bps: null }), 0.125);

// Normalization coerces numeric strings and keeps optional display fields.
const normalized = normalizeMonitorSample(
  {
    ts: '1700000000',
    client_type: 'wired',
    index: '3',
    state: 'online',
    tx_bps: '125000',
    rx_bps: '125000',
    ping_wan_loss: '0.5',
    dns_ok: 'true',
    device_name: 'lab',
  },
  'fallback-device'
);
assert.equal(normalized.device_id, 'fallback-device');
assert.equal(normalized.ts, 1700000000);
assert.equal(normalized.index, 3);
assert.equal(normalized.tx_bps, 125000);
assert.equal(normalized.ping_wan_loss, 0.5);
assert.equal(normalized.dns_ok, true);
assert.equal(normalized.client_type, 'wired');
assert.equal(normalized.device_name, 'lab');
assert.equal(normalizeMonitorSample({ index: 1 }), null, 'missing ts/device dropped');
assert.equal(normalizeMonitorSample({ ts: 1 }), null, 'missing device dropped');

// ── health ──
assert.equal(linkState(0), 'ok');
assert.equal(linkState(0.99), 'ok');
assert.equal(linkState(1), 'fail', 'exactly 1.0 = total failure');
assert.equal(linkState(null), 'unknown');
assert.equal(linkState(undefined), 'unknown');
assert.equal(dnsState(true), 'ok');
assert.equal(dnsState(false), 'fail');
assert.equal(dnsState(null), 'unknown');
assert.equal(httpState(200), 'ok');
assert.equal(httpState(301), 'ok');
assert.equal(httpState(500), 'ok', 'any HTTP response proves reachability');
assert.equal(httpState(0), 'unknown', '000 (no response) is not a status code');
assert.equal(httpState(null), 'unknown');
assert.equal(httpState(null, 3000), 'fail', 'curl elapsed time confirms an HTTP attempt');
assert.equal(healthTone({ ping_dut_loss: 0, ping_wan_loss: 0 }), 'ok');
assert.equal(healthTone({ ping_dut_loss: 1, ping_wan_loss: 0 }), 'dut');
assert.equal(healthTone({ ping_dut_loss: 0, ping_wan_loss: 1 }), 'wan');
assert.equal(healthTone({ ping_dut_loss: 1, ping_wan_loss: 1 }), 'wan', 'both down = wan/red once');
assert.equal(healthTone({ ping_dut_loss: null, ping_wan_loss: null }), 'unknown');
assert.equal(worstHealthTone('ok', 'dut'), 'dut');
assert.equal(worstHealthTone('dut', 'wan'), 'wan');
assert.equal(worstHealthTone('unknown', 'ok'), 'unknown');

const latest = [
  sample({ index: 0 }),
  sample({ index: 1, ping_dut_loss: 1, ping_wan_loss: 0 }),
  sample({ index: 2, ping_dut_loss: 0, ping_wan_loss: 1 }),
  sample({ index: 3, ping_dut_loss: null, ping_wan_loss: null }),
];
const healthSummary = summarizeHealth(latest);
assert.deepEqual(
  {
    total: healthSummary.total,
    ok: healthSummary.ok,
    dutOnly: healthSummary.dutOnly,
    wanBroken: healthSummary.wanBroken,
    unknown: healthSummary.unknown,
    dutFails: healthSummary.dutFails,
    wanFails: healthSummary.wanFails,
  },
  { total: 4, ok: 1, dutOnly: 1, wanBroken: 1, unknown: 1, dutFails: 1, wanFails: 1 }
);
close(healthSummary.rate, 100 / 3, 'health rate among clients with results');
assert.equal(summarizeHealth([]).rate, null, 'no clients → null rate');

// ── aggregate: per-round rate sum, WAN averages, as-of health share ──
const agg = aggregateMonitor([
  sample({ ts: 100, index: 0, tx_rate: 100, ping_wan_rtt: 20, ping_wan_loss: 0 }),
  sample({ ts: 100, index: 1, tx_rate: 50, ping_wan_rtt: 40, ping_wan_loss: 1 }),
  sample({ ts: 110, index: 0, tx_rate: 120, ping_wan_rtt: 30, ping_wan_loss: 0 }),
  sample({ ts: 110, index: 1, tx_rate: 80, ping_wan_rtt: 10, ping_wan_loss: 0 }),
]);
assert.deepEqual(agg.rateSeries, [
  { x: 100, y: 150 },
  { x: 110, y: 200 },
]);
assert.deepEqual(agg.wanRttSeries, [
  { x: 100, y: 30 },
  { x: 110, y: 20 },
]);
assert.deepEqual(agg.wanLossSeries, [
  { x: 100, y: 50 },
  { x: 110, y: 0 },
]);
// Four connectivity lines: DUT / WAN (public) / DNS / HTTP success share.
assert.deepEqual(agg.dutOkSeries, [
  { x: 100, y: 100 },
  { x: 110, y: 100 },
]);
assert.deepEqual(agg.wanOkSeries, [
  { x: 100, y: 50 },
  { x: 110, y: 100 },
]);
assert.deepEqual(agg.dnsOkSeries, [
  { x: 100, y: 100 },
  { x: 110, y: 100 },
]);
assert.deepEqual(agg.httpOkSeries, [
  { x: 100, y: 100 },
  { x: 110, y: 100 },
]);
// Measured failures count, and a 5xx response proves the HTTP path is reachable.
const connAgg = aggregateMonitor([
  sample({ ts: 200, index: 0, ping_dut_loss: 1, ping_wan_loss: 0, dns_ok: false, http_code: null }),
  sample({ ts: 200, index: 1, ping_dut_loss: 0, ping_wan_loss: 0, dns_ok: true, http_code: 500 }),
  sample({ ts: 200, index: 2, ping_dut_loss: null, ping_wan_loss: null, dns_ok: null,
    http_code: null, http_ms: null }),
]);
assert.deepEqual(connAgg.dutOkSeries, [{ x: 200, y: 50 }]);
assert.deepEqual(connAgg.wanOkSeries, [{ x: 200, y: 100 }]);
assert.deepEqual(connAgg.dnsOkSeries, [{ x: 200, y: 50 }]);
assert.deepEqual(connAgg.httpOkSeries, [{ x: 200, y: 50 }]);
assert.equal(agg.latestTs, 110);
assert.equal(agg.latestRate, 200);
assert.equal(agg.latestWanRtt, 20);
assert.equal(agg.latestWanLoss, 0);
assert.equal(agg.totalSamples, 4);
assert.equal(agg.summary.total, 2);
assert.equal(agg.summary.ok, 2);
assert.equal(agg.summary.rate, 100);

const missingProbes = {
  ping_dut_loss: null, ping_dut_rtt: null, ping_wan_loss: null, ping_wan_rtt: null,
  dns_ok: null, dns_ms: null, http_code: null, http_ms: null,
};
const failedProbes = {
  ping_dut_loss: 1, ping_dut_rtt: null, ping_wan_loss: 1, ping_wan_rtt: null,
  dns_ok: false, http_code: null, http_ms: 3000,
};
const outageSamples = Array.from({ length: 10 }, (_, index) => sample({
  ts: 310, index, ...missingProbes,
}));
const missingRound = aggregateMonitor(outageSamples);
assert.equal(missingRound.summary.total, 10);
assert.equal(missingRound.summary.unknown, 10);
assert.equal(missingRound.summary.rate, null, 'missing samples do not report a 0% health score');

const interrupted = aggregateMonitor([
  ...outageSamples.map(({ index }) => sample({ ts: 300, index })),
  ...outageSamples,
  ...outageSamples.map(({ index }) => sample({ ts: 320, index, ...failedProbes })),
  ...outageSamples.map(({ index }) => sample({ ts: 330, index })),
]);
for (const series of [
  interrupted.dutOkSeries, interrupted.wanOkSeries, interrupted.dnsOkSeries, interrupted.httpOkSeries,
]) {
  assert.deepEqual(series, [
    { x: 300, y: 100 }, { x: 310, y: null }, { x: 320, y: 0 }, { x: 330, y: 100 },
  ]);
}
assert.equal(summarizeHealth([sample(failedProbes)]).rate, 0, 'confirmed failures remain at 0%');
// Empty input is safe.
const emptyAgg = aggregateMonitor([]);
assert.deepEqual(emptyAgg.rateSeries, []);
assert.deepEqual(emptyAgg.dutOkSeries, []);
assert.deepEqual(emptyAgg.wanOkSeries, []);
assert.deepEqual(emptyAgg.dnsOkSeries, []);
assert.deepEqual(emptyAgg.httpOkSeries, []);
assert.equal(emptyAgg.latestTs, null);
assert.equal(emptyAgg.latestRate, null);

// ── mergeMonitorSamples: window, dedupe, sort, cap per client ──
const now = 5000;
const cutoff = now - MONITOR_WINDOW_S;
const merged = mergeMonitorSamples(
  [
    sample({ ts: cutoff - 1, index: 0, tx_rate: 1 }), // outside window
    sample({ ts: cutoff, index: 0, tx_rate: 2 }), // exactly at cutoff → kept
    sample({ ts: 4900, index: 0, tx_rate: 3 }),
    sample({ ts: 4950, index: 1, tx_rate: 4 }),
  ],
  [
    sample({ ts: 4900, index: 0, tx_rate: 33 }), // same (client, ts): incoming wins
    sample({ ts: 4960, index: 0, tx_rate: 5 }),
  ],
  now
);
assert.deepEqual(
  merged.map((row) => [row.ts, row.index, row.tx_rate]),
  [
    [cutoff, 0, 2],
    [4900, 0, 33],
    [4950, 1, 4],
    [4960, 0, 5],
  ],
  'merged rows sorted by ts, deduped, windowed'
);
assert.equal(pruneMonitorWindow([sample({ ts: cutoff - 0.001 }), sample({ ts: cutoff })], now).length, 1);
close(MONITOR_MAX_ROWS_PER_CLIENT, 720, 'documented per-client cap');

// capMonitorRows keeps the NEWEST N rows per client (input sorted asc).
const many = [];
for (let i = 0; i < 725; i += 1) many.push(sample({ ts: 1000 + i, index: 0 }));
many.push(sample({ ts: 1000, index: 1 }), sample({ ts: 1725, index: 1 }));
const capped = capMonitorRows(many, MONITOR_MAX_ROWS_PER_CLIENT);
const client0 = capped.filter((row) => row.index === 0);
assert.equal(client0.length, 720, 'per-client cap enforced');
assert.equal(client0[0].ts, 1005, 'oldest rows dropped first');
assert.equal(client0[client0.length - 1].ts, 1724, 'newest row kept');
assert.equal(capped.filter((row) => row.index === 1).length, 2, 'cap is per client');
// mergeMonitorSamples applies the same cap.
const mergedCapped = mergeMonitorSamples([], many, 1800);
assert.equal(mergedCapped.filter((row) => row.index === 0).length, 720);
assert.equal(mergeMonitorSamples([], [], 5000).length, 0);

// ── buildLanePoints: Mbps, failure baselines, gaps and downsampling ──
const lane = buildLanePoints(
  [
    sample({ ts: 1, index: 0, rx_bps: 125_000, tx_bps: 0, ping_wan_loss: 0 }),
    sample({ ts: 2, index: 0, state: 'offline', rx_bps: null, tx_bps: null, ping_wan_loss: null }),
    sample({ ts: 3, index: 0, state: 'offline', rx_bps: null, tx_bps: null, ping_wan_loss: 1 }),
    sample({ ts: 4, index: 0, rx_bps: 250_000, tx_bps: 0, ping_dut_loss: 1, ping_wan_loss: 0 }),
  ],
  96
);
assert.equal(lane.length, 4);
assert.deepEqual(lane[0], { x: 1, y: 1, tone: 'ok' });
assert.deepEqual(lane[1], { x: 2, y: null, tone: 'unknown' }, 'offline with no failure breaks trace');
assert.deepEqual(lane[2], { x: 3, y: 0, tone: 'wan' }, 'offline with WAN failure keeps baseline');
assert.deepEqual(lane[3], { x: 4, y: 2, tone: 'dut' });
// No raw throughput → 0 Mbps on the failure baseline (not NaN/null).
assert.equal(lane[2].y, 0);

// 10 samples → maxPoints 4: bucket averages (Mbps), older buckets worst tone,
// newest bucket ends on the latest tone.
const laneInput = Array.from({ length: 10 }, (_, i) =>
  sample({
    ts: 100 + i,
    index: 0,
    rx_bps: 125_000,
    tx_bps: 0,
    ping_wan_loss: i === 1 ? 1 : 0,
    ping_dut_loss: i === 9 ? 1 : 0,
  })
);
const down = buildLanePoints(laneInput, 4);
assert.equal(down.length, 4, 'downsampled to <= maxPoints');
assert.deepEqual(down.map((p) => p.x), [102, 105, 108, 109]);
assert.ok(down.every((p) => p.y === 1), 'bucket mean throughput in Mbps');
assert.equal(down[0].tone, 'wan', 'older bucket keeps the worst tone');
assert.equal(down[1].tone, 'ok');
assert.equal(down[2].tone, 'ok');
assert.equal(down[3].tone, 'dut', 'newest bucket ends on the latest reading');
assert.equal(buildLanePoints([], 4).length, 0);

// ── live-client filter: deleted / replaced clients must not be counted ──
// Reported bug: only 2 wired clients existed on a device, yet the health card
// showed 15 clients — the 30-minute sample window still contained rows of
// deleted wired clients and of previously cleaned-up wireless VIFs.
const clientKey = (client_type, index) =>
  monitorClientKey({ device_id: 'd1', client_type, index });
const liveMap = new Map([
  [clientKey('wired', 0), '02:64:17:98:b4:4b'],
  [clientKey('wired', 1), '02:7a:1c:a1:f9:9e'],
]);
const mixedSamples = [
  // deleted wired clients (indices 2) — stale rows still inside the window
  sample({ ts: 1000, index: 2, client_type: 'wired', iface: 'wcl2', mac: 'aa:00:00:00:00:02' }),
  // old generation of the re-created client at index 0 (different MAC)
  sample({ ts: 1000, index: 0, client_type: 'wired', iface: 'wcl0', mac: '02:19:35:2b:c4:82' }),
  // previously cleaned-up wireless VIFs
  sample({ ts: 1000, index: 0, client_type: 'wireless', iface: 'phy1-sta0' }),
  // the two live wired clients (uppercase MAC must match case-insensitively)
  sample({ ts: 1100, index: 0, client_type: 'wired', iface: 'wcl0', mac: '02:64:17:98:b4:4b' }),
  sample({ ts: 1200, index: 1, client_type: 'wired', iface: 'wcl1', mac: '02:7A:1C:A1:F9:9E' }),
];
const liveFiltered = filterLiveClientSamples(mixedSamples, liveMap);
assert.equal(liveFiltered.length, 2, 'only samples of live clients survive');
assert.deepEqual(
  liveFiltered.map((s) => s.index).sort(),
  [0, 1],
  'stale wired indices 2 and old wireless keys are dropped'
);
assert.equal(
  aggregateMonitor(liveFiltered).summary.total,
  2,
  'health summary counts only live clients (was 15)'
);
assert.equal(buildClientRows(liveFiltered, ['d1']).length, 2, 'rows only for live clients');
assert.deepEqual(filterLiveClientSamples(mixedSamples, new Map()), [], 'no live clients -> no rows');

const unverifiedSamples = filterLiveClientSamples(mixedSamples, new Map(), (row) => row.device_id !== 'd1');
assert.deepEqual(unverifiedSamples, mixedSamples.filter((row) => row.device_id === 'd1'));
// Unknown MAC on either side: fall back to key-only matching (cannot disambiguate).
const macUnknown = filterLiveClientSamples(
  [sample({ ts: 1200, index: 0, client_type: 'wired', iface: 'wcl0', mac: 'aa:bb:cc:dd:ee:00' })],
  new Map([[clientKey('wired', 0), '']])
);
assert.equal(macUnknown.length, 1, 'unknown live MAC falls back to key-only match');

console.log('monitor data: all assertions passed');
