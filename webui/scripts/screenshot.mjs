#!/usr/bin/env node
/**
 * Zero-dependency screenshot capture over the Chrome DevTools Protocol:
 * launches headless Edge, intercepts /api/* with fixtures (a real device
 * is never touched), drives the page (tab clicks, scan) and writes the
 * shot matrix to webui/shots/.
 *
 * Run (cwd = webui/):  node scripts/screenshot.mjs [name-filter]
 * Requires the app server at http://127.0.0.1:8765 (see plan §Global).
 */

import { spawn } from 'node:child_process';
import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { fixtures, statePayload } from './fixtures.mjs';

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const PAGE = 'http://127.0.0.1:8765';
const PORT = 9333;
const SHOTS_DIR = fileURLToPath(new URL('../shots/', import.meta.url));
const PROFILE = join(tmpdir(), 'bpi-cdp-profile');

const TAB_INDEX = { system: 0, wireless: 1, wired: 2, capture: 3 };

/** Teeth-check constant for the empty-state probe (temporarily wrong → run fails). */
const EMPTY_PROBE = 'No results yet';

const SHOTS = [
  { name: '01-disconnected-system', variant: 'disconnected', tab: 'system', width: 1440, height: 900, keyboard: true },
  { name: '02-empty-wireless', variant: 'empty', tab: 'wireless', width: 1440, height: 900 },
  { name: '03-data-wireless', variant: 'data', tab: 'wireless', width: 1440, height: 900, scan: true },
  { name: '04-data-wired', variant: 'data', tab: 'wired', width: 1440, height: 900 },
  { name: '05-capturing-capture', variant: 'capturing', tab: 'capture', width: 1440, height: 900, expect: '.chip--live' },
  { name: '06-data-wireless-narrow', variant: 'data', tab: 'wireless', width: 480, height: 900, scan: true, layout: 'narrow' },
  { name: '07-data-wired-zh', variant: 'data', tab: 'wired', width: 1440, height: 900, lang: 'zh', expectText: '虚拟有线客户端' },
  { name: '08-system-data', variant: 'data', tab: 'system', width: 1440, height: 900 },
  {
    name: '09-message-error',
    variant: 'disconnected',
    tab: 'system',
    width: 1440,
    height: 900,
    connectFail: true,
    overlays: true,
  },
  {
    name: '10-live-degraded',
    variant: 'live',
    tab: 'system',
    width: 1440,
    height: 900,
    expect: '.rail__vitals',
  },
  { name: '11-disconnect-flow', variant: 'data', tab: 'system', width: 1440, height: 900, disconnectFlow: true },
  { name: '12-light-data-wireless', theme: 'light', variant: 'data', tab: 'wireless', width: 1440, height: 900 },
  { name: '13-light-disconnected', theme: 'light', variant: 'disconnected', tab: 'system', width: 1440, height: 900 },
  { name: '14-os-light-follow', theme: 'os-light', variant: 'data', tab: 'system', width: 1440, height: 900 },
  {
    name: '15-os-light-override-dark',
    theme: 'os-light',
    stored: 'dark',
    variant: 'data',
    tab: 'wireless',
    width: 1440,
    height: 900,
  },
  { name: '16-browse-modal', variant: 'data', tab: 'capture', width: 1440, height: 900, browse: true, expect: '.ant-modal' },
];

/** Variants whose readiness is "shell present" rather than "LED lit". */
const SHELL_ONLY = new Set(['disconnected', 'live']);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function until(fn, label, timeout = 10000) {
  const start = Date.now();
  for (;;) {
    let ok = false;
    try {
      ok = await fn();
    } catch {
      /* keep polling */
    }
    if (ok) return;
    if (Date.now() - start > timeout) throw new Error(`timeout waiting for ${label}`);
    await sleep(120);
  }
}

async function waitForDevTools() {
  await until(async () => {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      return r.ok;
    } catch {
      return false;
    }
  }, 'CDP endpoint', 20000);
}

async function newTarget() {
  let res = await fetch(`http://127.0.0.1:${PORT}/json/new?${encodeURIComponent(PAGE)}`, { method: 'PUT' });
  if (!res.ok) res = await fetch(`http://127.0.0.1:${PORT}/json/new?${encodeURIComponent(PAGE)}`);
  if (!res.ok) throw new Error(`cannot create target: HTTP ${res.status}`);
  return res.json();
}

/** Connect to a page target; returns { send, on, close }.
 *  Pending CDP calls time out (15s) and a dead socket fails them all, so a
 *  crashed renderer surfaces as a shot failure instead of a hung matrix. */
function connect(wsUrl) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    let seq = 0;
    const pending = new Map();
    const listeners = new Map();
    const failAll = (why) => {
      for (const { rej } of pending.values()) rej(new Error(why));
      pending.clear();
    };

    ws.onopen = () =>
      resolve({
        send(method, params = {}) {
          const id = ++seq;
          ws.send(JSON.stringify({ id, method, params }));
          return new Promise((res, rej) => {
            const timer = setTimeout(() => {
              if (pending.delete(id)) rej(new Error(`CDP timeout: ${method}`));
            }, 15000);
            pending.set(id, {
              res: (v) => {
                clearTimeout(timer);
                res(v);
              },
              rej: (e) => {
                clearTimeout(timer);
                rej(e);
              },
            });
          });
        },
        on(method, fn) {
          if (!listeners.has(method)) listeners.set(method, new Set());
          listeners.get(method).add(fn);
          return () => listeners.get(method)?.delete(fn);
        },
        close() {
          try {
            ws.close();
          } catch {
            /* already closed */
          }
        },
      });
    ws.onerror = () => {
      failAll('CDP websocket error');
      reject(new Error('CDP websocket error'));
    };
    ws.onclose = () => failAll('CDP websocket closed');
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id !== undefined && pending.has(msg.id)) {
        const { res, rej } = pending.get(msg.id);
        pending.delete(msg.id);
        if (msg.error) rej(new Error(msg.error.message));
        else res(msg.result);
        return;
      }
      if (msg.method) {
        for (const fn of listeners.get(msg.method) ?? []) fn(msg.params);
      }
    };
  });
}

async function captureShot(session, shot) {
  const { send, on } = session;

  // Pin the language per shot: the profile is shared across shots, so a
  // zh shot would otherwise leak into later captures.
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `try { localStorage.setItem('bpi-vif-manager-lang', ${JSON.stringify(shot.lang ?? 'en')}); } catch (e) {}`,
  });

  // Theme injection (spec §6): explicit shots pin localStorage; os-* shots
  // clear it and emulate prefers-color-scheme instead. Shots without a
  // theme field pin 'dark' so the shared profile can never flip them.
  const osMode = shot.theme === 'os-light' || shot.theme === 'os-dark' ? shot.theme.slice(3) : null;
  const storedTheme = shot.stored ?? (osMode ? null : shot.theme ?? 'dark');
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: storedTheme
      ? `try { localStorage.setItem('bpi-vif-manager-theme', ${JSON.stringify(storedTheme)}); } catch (e) {}`
      : `try { localStorage.removeItem('bpi-vif-manager-theme'); } catch (e) {}`,
  });
  if (osMode) {
    await send('Emulation.setEmulatedMedia', {
      features: [{ name: 'prefers-color-scheme', value: osMode }],
    });
  }
  const wantTheme = storedTheme ?? osMode ?? 'dark';
  await send('Emulation.setDeviceMetricsOverride', {
    width: shot.width,
    height: shot.height,
    deviceScaleFactor: 1,
    mobile: false,
  });

  const { routes } = fixtures(shot.variant);
  if (shot.connectFail) {    // Floating-layer check: force a failed connect so the message
    // notification renders over the dark theme (plan §9.3 item 3).
    routes.push({
      method: 'POST',
      match: '/api/connect',
      body: JSON.stringify({ ok: false, error: { stage: 'auth', message: 'Authentication failed. Check password.' } }),
    });
  }
  if (shot.disconnectFlow) {
    // The disconnect click must never reach the real server: mock the call,
    // and serve "connected" state until it happens, "disconnected" after.
    let gone = false;
    routes.unshift({
      method: 'POST',
      match: '/api/disconnect',
      body: () => {
        gone = true;
        return JSON.stringify({ ok: true, data: {} });
      },
    });
    routes.unshift({
      method: 'GET',
      match: '/api/state',
      body: () => statePayload(gone ? 'disconnected' : 'data'),
    });
  }
  const eventsRoute = routes.find((r) => r.match === '/api/events');
  let eventsServed = 0;

  await send('Fetch.enable', {
    patterns: [{ urlPattern: `*${new URL(PAGE).host}/api*`, requestStage: 'Request' }],
  });
  on('Fetch.requestPaused', async (params) => {
    try {
      const { requestId, request } = params;
      const fulfill = (body, contentType) =>
        send('Fetch.fulfillRequest', {
          requestId,
          responseCode: 200,
          responseHeaders: [{ name: 'Content-Type', value: contentType }],
          body: Buffer.from(body, 'utf8').toString('base64'),
        });
      if (request.url.includes('/api/events')) {
        // First request gets the full stream; later reconnects get an empty
        // body so fixture events (esp. logs) are not re-delivered every 3s.
        // The 'live' variant has no events route: pass the stream through.
        if (!eventsRoute) {
          await send('Fetch.continueRequest', { requestId });
          return;
        }
        const body = eventsServed === 0 ? eventsRoute.body : '';
        eventsServed += 1;
        await fulfill(body, 'text/event-stream');
        return;
      }
      const route = routes.find((r) => r.method === request.method && request.url.includes(r.match));
      if (route) {
        const payload = typeof route.body === 'function' ? route.body() : route.body;
        await fulfill(payload, route.contentType ?? 'application/json');
      } else await send('Fetch.continueRequest', { requestId });
    } catch (e) {
      console.error('routing error:', e.message);
    }
  });

  const evalJs = async (expression) => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || 'evaluate failed');
    return r.result?.value;
  };

  await send('Page.navigate', { url: PAGE });
  await until(() => evalJs(`document.readyState === 'complete'`), 'page load');
  await until(() => evalJs(`!!document.querySelector('.rail')`), 'rail');
  // The resolved theme must match the shot's branch (spec §6 behaviour table).
  await until(
    () => evalJs(`document.documentElement.dataset.theme === ${JSON.stringify(wantTheme)}`),
    `data-theme=${wantTheme}`
  );
  if (!SHELL_ONLY.has(shot.variant)) {
    await until(() => evalJs(`!!document.querySelector('.led--on')`), 'connected LED');
  }

  const idx = TAB_INDEX[shot.tab];
  if (idx > 0) {
    await evalJs(`document.querySelectorAll('[role="tab"]')[${idx}].click()`);
    await until(() => evalJs(`!document.querySelector('#panel-${shot.tab}').hidden`), `pane ${shot.tab}`);
  }

  if (shot.browse) {
    await evalJs(
      `(() => { const b = [...document.querySelectorAll('button')].find((x) => x.textContent.includes('Browse')); if (b) b.click(); return !!b; })()`
    );
    await until(() => evalJs(`!!document.querySelector('.ant-modal')`), 'browse modal');
  }

  if (shot.scan) {
    await evalJs(
      `(() => { const b = [...document.querySelectorAll('button')].find((x) => x.textContent.trim() === 'Scan'); if (b) b.click(); return !!b; })()`
    );
    // The AP table is the only place an SSID from the fixture appears
    // (the client table has no SSID column), so this is unambiguous.
    await until(
      () => evalJs(`document.querySelector('#panel-wireless')?.innerText.includes('Lab-AP-2G') === true`),
      'AP rows after scan'
    );
  } else if (shot.variant === 'empty') {
    // Deferred minor #5: pin the empty variant to the new empty-state copy,
    // not merely to "some content rendered".
    try {
      await until(
        () =>
          evalJs(`(() => {
            const p = document.querySelector('#panel-${shot.tab}');
            if (!p) return false;
            return p.innerText.includes(${JSON.stringify(EMPTY_PROBE)}) && p.innerText.includes('No wireless clients yet');
          })()`),
        'empty-state copy'
      );
    } catch (e) {
      const dump = await evalJs(
        `JSON.stringify({ probe: ${JSON.stringify(EMPTY_PROBE)}, text: (document.querySelector('#panel-${shot.tab}')?.innerText ?? '(none)').slice(0, 500) })`
      );
      throw new Error(`${e.message} — ${dump}`);
    }
  } else {
    try {
      await until(
        () =>
          evalJs(`(() => {
            const p = document.querySelector('#panel-${shot.tab}');
            if (!p) return false;
            return (
              p.querySelectorAll('.ant-table-tbody tr.ant-table-row').length > 0 ||
              !!p.querySelector('.ant-table-placeholder') ||
              !!p.querySelector('.ant-empty') ||
              p.querySelectorAll('.ant-descriptions-row').length > 0
            );
          })()`),
        `content of ${shot.tab}`
      );
    } catch (e) {
      const dump = await evalJs(`(() => {
        const p = document.querySelector('#panel-${shot.tab}');
        if (!p) return '(no pane)';
        return JSON.stringify({
          tables: p.querySelectorAll('.ant-table').length,
          rows: p.querySelectorAll('.ant-table-tbody tr.ant-table-row').length,
          empty: !!p.querySelector('.ant-empty'),
          placeholder: !!p.querySelector('.ant-table-placeholder'),
          bodyHtml: (p.querySelector('.ant-table-tbody') ?? {}).outerHTML?.slice(0, 300) ?? null,
          text: p.innerText.slice(0, 200),
        });
      })()`);
      throw new Error(`${e.message} — probe: ${dump}`);
    }
  }

  await sleep(400);
  if (shot.expect) {
    await until(() => evalJs(`!!document.querySelector(${JSON.stringify(shot.expect)})`), `selector ${shot.expect}`);
  }

  // Disconnect flow (deferred minor #3): readings must go — when the
  // device is gone, not keep the last frame under an unlit LED.
  if (shot.disconnectFlow) {
    await evalJs(`document.querySelector('.rail__conn button')?.click()`);
    await until(() => evalJs(`!document.querySelector('.led--on')`), 'LED off after disconnect');
    await until(
      () => evalJs(`document.querySelector('.readout__value')?.textContent.includes('—') === true`),
      'vitals cleared after disconnect'
    );
    await until(() => evalJs(`!!document.getElementById('rail-host')`), 'form returns after disconnect');
  }
  if (shot.expectText) {
    await until(
      () => evalJs(`document.body.innerText.includes(${JSON.stringify(shot.expectText)})`),
      `text ${shot.expectText}`
    );
  }

  // Narrow-viewport layout contract (spec §6): connection and vitals sit
  // side by side, language/exit right-aligned.
  if (shot.layout === 'narrow') {
    const ok = await evalJs(`(() => {
      const conn = document.querySelector('.rail__conn');
      const vitals = document.querySelector('.rail__vitals');
      const foot = document.querySelector('.rail__section--foot');
      if (!conn || !vitals || !foot) return false;
      const c = conn.getBoundingClientRect();
      const v = vitals.getBoundingClientRect();
      const f = foot.getBoundingClientRect();
      const sideBySide = Math.abs(c.top - v.top) < 4 && v.left >= c.right - 1;
      // Last button in the foot = Exit (the theme toggle is also an .ant-btn).
      const btns = foot.querySelectorAll('.ant-btn');
      const btn = btns[btns.length - 1];
      const footRight = btn ? Math.abs(btn.getBoundingClientRect().right - (f.right - 16)) < 4 : false;
      return sideBySide && footRight;
    })()`);
    if (!ok) {
      const dump = await evalJs(`(() => {
        const conn = document.querySelector('.rail__conn');
        const vitals = document.querySelector('.rail__vitals');
        const foot = document.querySelector('.rail__section--foot');
        const r = (el) => (el ? JSON.parse(JSON.stringify(el.getBoundingClientRect())) : null);
        const btn = foot?.querySelector('.ant-btn');
        const out = {
          innerWidth: window.innerWidth,
          railDir: getComputedStyle(document.querySelector('.rail')).flexDirection,
          railWrap: getComputedStyle(document.querySelector('.rail')).flexWrap,
          railGap: getComputedStyle(document.querySelector('.rail')).gap,
          railRect: r(document.querySelector('.rail')),
          connFlex: conn ? getComputedStyle(conn).flex : null,
          vitalsFlex: vitals ? getComputedStyle(vitals).flex : null,
          conn: r(conn), vitals: r(vitals), foot: r(foot), btn: r(btn),
          footJustify: foot ? getComputedStyle(foot).justifyContent : null,
        };
        return JSON.stringify(out);
      })()`);
      throw new Error(`narrow layout contract failed — ${dump}`);
    }
  }

  // Floating-layer check (plan §9.3 item 3): failed-connect message +
  // an open Select dropdown, both over the dark theme.
  if (shot.overlays) {
    await evalJs(
      `(() => { const b = document.querySelector('.rail__conn .ant-btn-primary'); if (b) b.click(); return !!b; })()`
    );
    await until(() => evalJs(`!!document.querySelector('.ant-message')`), 'error message');
    await evalJs(
      `document.querySelector('.rail__section--foot .ant-select-selector')?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))`
    );
    await until(
      () => evalJs(`document.querySelector('.ant-select-dropdown')?.classList.contains('ant-select-dropdown-hidden') === false`),
      'select dropdown'
    );
  }

  // Keyboard walkthrough (plan §9.6), run on the flagged shot only.
  if (shot.keyboard) {
    const active = () =>
      evalJs(`(() => {
        const a = document.activeElement;
        if (!a) return 'none';
        return a.tagName + '|' + (a.innerText || a.getAttribute('aria-label') || a.id || '').replace(/\\s+/g, ' ').slice(0, 24);
      })()`);
    const press = async (key, code, vk, text) => {
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: vk, text });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk });
      await sleep(60);
    };
    const order = [];
    for (let i = 0; i < 6; i++) {
      await press('Tab', 'Tab', 9);
      order.push(await active());
    }
    console.log(`  [kbd] Tab order: ${order.join('  ->  ')}`);
    await evalJs(`document.querySelectorAll('[role="tab"]')[0].focus()`);
    await press('ArrowDown', 'ArrowDown', 40);
    const afterDown = await evalJs(`document.querySelector('[role="tab"][aria-selected="true"]')?.id ?? 'none'`);
    await press('ArrowUp', 'ArrowUp', 38);
    const afterUp = await evalJs(`document.querySelector('[role="tab"][aria-selected="true"]')?.id ?? 'none'`);
    console.log(`  [kbd] ArrowDown → ${afterDown}, ArrowUp → ${afterUp}`);
    await evalJs(`document.querySelector('.console__toggle')?.focus()`);
    const focusTag = await active();
    await press('Enter', 'Enter', 13, '\r');
    const collapsed = await evalJs(`document.querySelector('.console__toggle')?.getAttribute('aria-expanded')`);
    const bodyWhileCollapsed = await evalJs(`!!document.getElementById('log-body')`);
    const chevCollapsedDown = await evalJs(
      `document.querySelector('.console__chevron .anticon')?.classList.contains('anticon-down') === true`
    );
    await press('Enter', 'Enter', 13, '\r');
    const reopened = await evalJs(`document.querySelector('.console__toggle')?.getAttribute('aria-expanded')`);
    const chevOpenUp = await evalJs(
      `document.querySelector('.console__chevron .anticon')?.classList.contains('anticon-up') === true`
    );
    console.log(
      `  [kbd] focus: ${focusTag}; aria-expanded ${collapsed} -> ${reopened}; ` +
        `body-while-collapsed=${bodyWhileCollapsed}; chevron down@collapsed=${chevCollapsedDown} up@open=${chevOpenUp}`
    );
    if (collapsed !== 'false' || reopened !== 'true') throw new Error('keyboard toggle contract failed');
    if (!bodyWhileCollapsed) throw new Error('aria-controls target must stay in the DOM while collapsed');
    if (!chevCollapsedDown || !chevOpenUp) throw new Error('chevron must point down while collapsed and up while open');
    if (afterDown !== 'tab-wireless' || afterUp !== 'tab-system') {
      throw new Error(`keyboard nav contract failed: ${afterDown}/${afterUp}`);
    }
  }

  const { data } = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(join(SHOTS_DIR, `${shot.name}.png`), Buffer.from(data, 'base64'));
}

async function main() {
  mkdirSync(SHOTS_DIR, { recursive: true });

  try {
    const r = await fetch(`${PAGE}/api/state`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
  } catch (e) {
    console.error(`server not reachable at ${PAGE} (${e.message}) — start it first`);
    process.exit(1);
  }

  rmSync(PROFILE, { recursive: true, force: true });
  const edge = spawn(
    EDGE,
    [
      '--headless=new',
      `--remote-debugging-port=${PORT}`,
      `--user-data-dir=${PROFILE}`,
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-gpu',
      'about:blank',
    ],
    { stdio: 'ignore' }
  );

  let failed = 0;
  try {
    await waitForDevTools();
    const filter = process.argv[2];
    const shots = SHOTS.filter((s) => !filter || s.name.includes(filter));
    for (const shot of shots) {
      let session;
      try {
        const target = await newTarget();
        session = await connect(target.webSocketDebuggerUrl);
        await session.send('Page.enable');
        await session.send('Runtime.enable');
        await captureShot(session, shot);
        console.log(`OK ${shot.name}`);
      } catch (e) {
        failed += 1;
        console.error(`FAIL ${shot.name}: ${e.message}`);
      } finally {
        session?.close();
      }
    }
  } finally {
    edge.kill();
  }
  process.exit(failed > 0 ? 1 : 0);
}

main();
