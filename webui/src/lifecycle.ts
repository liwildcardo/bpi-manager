/**
 * Tab-close lifecycle.
 *
 * `beforeunload` makes the browser show its native confirm dialog when the
 * tab is about to close (wording is browser-controlled). `pagehide` fires on
 * a real unload and sends the goodbye beacon, which starts the server-side
 * grace countdown toward exit + BPi restore. A (re)loaded page announces
 * itself with `apiHello`, cancelling that countdown — an F5 refresh must
 * never kill the tool.
 */

import { apiGoodbye, apiHello } from './api';

export function registerLifecycle(): void {
  window.addEventListener('beforeunload', (e) => {
    e.preventDefault();
    e.returnValue = '';
  });
  window.addEventListener('pagehide', () => apiGoodbye());
  void apiHello();
}
