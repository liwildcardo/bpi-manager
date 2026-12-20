// UI regression: the device strip collapses like the log bar, at BOTH the
// desktop width and the <=900px responsive breakpoint (the media query that
// wraps the strip and turns the scope cluster into a full-width row).
//
// Opt-in (needs a running app + local Chrome), not part of the *.test.mjs
// logic suite:
//   node webui/scripts/ui-verify-chstrip.mjs
//   APP_URL=http://127.0.0.1:8899/ CDP_PORT=9280 node webui/scripts/...
//
// Asserts per viewport: default open, collapse hides the card track and shows
// the summary, the strip shrinks by >=60px and the content below it moves up
// by the same amount, the scope cluster switches to a row, aria-expanded
// flips, the cluster still navigates (＋添加), and re-expand restores the
// exact original geometry. Exits non-zero on the first failed check.
import { spawn } from 'node:child_process';
import { mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as sleep } from 'node:timers/promises';

const HERE = dirname(fileURLToPath(import.meta.url));
const CHROME =
  process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const APP_URL = process.env.APP_URL || 'http://127.0.0.1:8899/';
const CDP_PORT = Number(process.env.CDP_PORT || 9280);
const PROFILE = join(tmpdir(), `vifleet-ui-verify-${CDP_PORT}`);
const VIEWPORTS = [
  { name: 'desktop 1432', width: 1432, height: 900 },
  { name: 'narrow 800', width: 800, height: 900 },
];

rmSync(PROFILE, { recursive: true, force: true });
mkdirSync(PROFILE, { recursive: true });
const consoleErrors = [];
const exceptions = [];
let exitCode = 1;
const chrome = spawn(
  CHROME,
  [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--mute-audio', '--hide-scrollbars', '--remote-allow-origins=*',
    `--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${PROFILE}`,
    `--window-size=${VIEWPORTS[0].width},${VIEWPORTS[0].height}`,
    '--force-device-scale-factor=1', 'about:blank',
  ],
  { stdio: 'ignore' }
);

function check(label, cond, detail) {
  if (!cond) throw new Error(`FAIL ${label} — ${JSON.stringify(detail)}`);
  console.log(`  ok  ${label}`);
}

async function waitFor(fn, timeoutMs, label) {
  const t0 = Date.now();
  let last;
  while (Date.now() - t0 < timeoutMs) {
    try {
      const v = await fn();
      if (v) return v;
    } catch (e) {
      last = e;
    }
    await sleep(200);
  }
  throw new Error(`timeout ${label}${last ? ': ' + last.message : ''}`);
}

async function main() {
  const page = await waitFor(async () => {
    const r = await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`);
    return (await r.json()).find((t) => t.type === 'page');
  }, 15000, 'chrome page');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener('open', res, { once: true });
    ws.addEventListener('error', rej, { once: true });
  });
  let seq = 0;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    let msg;
    try {
      msg = JSON.parse(String(ev.data));
    } catch {
      return;
    }
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? p.reject(new Error(msg.error.message)) : p.resolve(msg.result);
      return;
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      exceptions.push(msg.params.exceptionDetails?.exception?.description || msg.params.exceptionDetails?.text);
    }
    if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'warning', 'assert'].includes(msg.params.type)) {
      consoleErrors.push(msg.params.args.map((a) => a.value ?? a.description ?? '').join(' ').slice(0, 200));
    }
  });
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = ++seq;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`CDP timeout ${method}`));
      }, 30000);
      pending.set(id, {
        resolve: (v) => {
          clearTimeout(timer);
          resolve(v);
        },
        reject: (e) => {
          clearTimeout(timer);
          reject(e);
        },
      });
      ws.send(JSON.stringify({ id, method, params }));
    });
  const evaluate = async (expression) => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) {
      throw new Error('eval: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    }
    return r.result?.value;
  };
  const snap = () =>
    evaluate(`(() => {
      const strip = document.querySelector('.chstrip');
      const scroll = document.getElementById('chstrip-scroll');
      const toggle = document.querySelector('[data-chstrip-toggle]');
      const master = document.querySelector('.chstrip__master');
      const main = document.querySelector('.main__body');
      return {
        state: strip?.getAttribute('data-chstrip-state'),
        stripH: strip ? Math.round(strip.getBoundingClientRect().height) : null,
        scrollHidden: scroll ? getComputedStyle(scroll).display === 'none' : null,
        summary: document.querySelector('.chstrip__summary')?.innerText ?? null,
        ariaExpanded: toggle?.getAttribute('aria-expanded') ?? null,
        masterDir: master ? getComputedStyle(master).flexDirection : null,
        mainTop: main ? Math.round(main.getBoundingClientRect().top) : null,
        channels: document.querySelectorAll('.channel').length,
        overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      };
    })()`);

  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', { url: APP_URL });
  await waitFor(
    async () => {
      const t = await evaluate(`document.body ? document.body.innerText : ''`);
      return t && t.includes('192.168.1.1') ? t : null;
    },
    25000,
    'app loaded'
  );

  for (const vp of VIEWPORTS) {
    console.log(`[${vp.name}]`);
    await send('Emulation.setDeviceMetricsOverride', {
      width: vp.width,
      height: vp.height,
      deviceScaleFactor: 1,
      mobile: false,
    });
    await evaluate(`document.querySelector('[data-page="overview"]')?.click(); true`);
    await waitFor(
      async () => (await evaluate(`document.querySelectorAll('.channel').length`)) >= 2,
      15000,
      'channels rendered'
    );
    await sleep(500);

    const open = await snap();
    check(`${vp.name}: default open with cards`, open.state === 'open' && open.scrollHidden === false && open.channels >= 2, open);
    check(`${vp.name}: no horizontal overflow while open`, open.overflowX === false, open.overflowX);

    await evaluate(`document.querySelector('[data-chstrip-toggle]').click()`);
    await sleep(350);
    const down = await snap();
    check(`${vp.name}: collapsed hides the card track`, down.state === 'collapsed' && down.scrollHidden === true, down);
    check(`${vp.name}: summary replaces the cards`, typeof down.summary === 'string' && /\d/.test(down.summary), down.summary);
    check(`${vp.name}: strip shrinks by >=60px`, open.stripH - down.stripH >= 60, { open: open.stripH, down: down.stripH });
    check(`${vp.name}: content below moves up by the same amount`, open.mainTop - down.mainTop >= 60, { open: open.mainTop, down: down.mainTop });
    check(`${vp.name}: scope cluster becomes a row`, down.masterDir === 'row', down.masterDir);
    check(`${vp.name}: aria-expanded is false`, down.ariaExpanded === 'false', down.ariaExpanded);
    check(`${vp.name}: no overflow while collapsed`, down.overflowX === false, down.overflowX);

    // The cluster must stay functional while collapsed.
    await evaluate(`[...document.querySelectorAll('.chstrip__master-btn, .chstrip__add')]
      .find((b) => b.innerText.includes('添加')).click()`);
    await waitFor(
      async () => (await evaluate(`!!document.querySelector('.navrail__item--active[data-page="devices"]')`)),
      8000,
      'devices page active'
    );
    console.log(`  ok  ${vp.name}: ＋添加 still navigates while collapsed`);
    await evaluate(`document.querySelector('[data-page="overview"]').click()`);
    await sleep(400);

    await evaluate(`document.querySelector('[data-chstrip-toggle]').click()`);
    await sleep(350);
    const back = await snap();
    check(`${vp.name}: re-expand restores state and geometry`, back.state === 'open' && back.scrollHidden === false && Math.abs(back.stripH - open.stripH) <= 2 && Math.abs(back.mainTop - open.mainTop) <= 2, { open, back });
  }

  check('no console errors', consoleErrors.length === 0, consoleErrors.slice(0, 5));
  check('no page exceptions', exceptions.length === 0, exceptions.slice(0, 5));
  console.log('ALL PASS');
  exitCode = 0;
}

main()
  .catch((e) => {
    console.error(String(e?.stack || e));
  })
  .finally(async () => {
    try {
      chrome.kill();
    } catch {}
    await sleep(300);
    rmSync(PROFILE, { recursive: true, force: true });
    process.exit(exitCode);
  });
