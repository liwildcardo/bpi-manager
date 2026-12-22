import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { init, render } from 'gfm-wasm';

const wasm = readFileSync(new URL('../node_modules/gfm-wasm/dist/cmark.wasm', import.meta.url));
await init(wasm);
assert.match(render('person@evil.example'), /href="mailto:person@evil\.example"/);

const dynamicValues = [
  'https\\:\\/\\/evil.example/path',
  'www\\.evil.example/path',
  '`person@evil.example`',
];
for (const markdown of dynamicValues) {
  const html = render(markdown);
  assert.doesNotMatch(html, /<a\b/, `unexpected anchor for ${markdown}: ${html}`);
}
console.log('gfm autolinks: all assertions passed');
