import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'wireless-credentials.ts'), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const module = { exports: {} };
new Function('exports', 'module', outputText)(module.exports, module);
const { validateWirelessCredentials } = module.exports;

assert.equal(validateWirelessCredentials('none', ''), null);
assert.equal(validateWirelessCredentials('none', 'x'), 'invalid_vif_open_key');
assert.equal(validateWirelessCredentials('wep', 'x'), 'invalid_vif_wep_key');
assert.equal(validateWirelessCredentials('wep', '12345'), null);
assert.equal(validateWirelessCredentials('wep', '0123456789'), null);
assert.equal(validateWirelessCredentials('wep', '中文中文中'), 'invalid_vif_wep_key');
assert.equal(validateWirelessCredentials('wep', 'ééééé'), 'invalid_vif_wep_key');
for (const mode of ['psk', 'psk2', 'psk-mixed', 'sae', 'sae-mixed']) {
  assert.equal(validateWirelessCredentials(mode, 'x'), 'invalid_vif_psk');
  assert.equal(validateWirelessCredentials(mode, 'password123'), null);
}
assert.equal(validateWirelessCredentials('unknown', ''), 'invalid_vif_encryption');
console.log('wireless credentials: all assertions passed');
