export type WirelessCredentialError =
  | 'invalid_vif_psk'
  | 'invalid_vif_wep_key'
  | 'invalid_vif_open_key'
  | 'invalid_vif_encryption';

const PSK_MODES = new Set(['psk', 'psk2', 'psk-mixed', 'sae', 'sae-mixed']);
const WIRELESS_MODES = new Set(['none', 'wep', ...PSK_MODES]);

/** Validate every encryption mode offered by the wireless client form. */
export function validateWirelessCredentials(
  encryption: string,
  key: string
): WirelessCredentialError | null {
  const mode = encryption.split('+', 1)[0].trim().toLowerCase();
  if (!WIRELESS_MODES.has(mode)) return 'invalid_vif_encryption';
  if (mode === 'none') return key === '' ? null : 'invalid_vif_open_key';
  if (mode === 'wep') {
    const simpleAscii =
      (key.length === 5 || key.length === 13) &&
      /^[\x00-\x7f]*$/.test(key) &&
      !/[\x00-\x1f\x7f\uD800-\uDFFF]/u.test(key);
    const hexadecimal = /^(?:[0-9a-fA-F]{10}|[0-9a-fA-F]{26})$/.test(key);
    return simpleAscii || hexadecimal ? null : 'invalid_vif_wep_key';
  }
  const bytes = new TextEncoder().encode(key).length;
  const passphrase = bytes >= 8 && bytes <= 63 && !/[\0\r\n\uD800-\uDFFF]/u.test(key);
  const rawPsk = /^[a-fA-F0-9]{64}$/.test(key);
  return passphrase || rawPsk ? null : 'invalid_vif_psk';
}
