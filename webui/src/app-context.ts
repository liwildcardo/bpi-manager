/** Shared application state context (device session state from GET /api/state). */

import { createContext, useContext } from 'react';
import type { AppState, SystemInfoData } from './api';
import type { ThemeMode } from './theme';

export interface AppContextValue {
  appState: AppState | null;
  setAppState: (state: AppState | null) => void;
  /** Re-fetch GET /api/state and return it (null on failure). */
  refreshState: () => Promise<AppState | null>;
  connected: boolean;
  /** Live system info (polled every 5s while connected); null before the first fetch. */
  sys: SystemInfoData | null;
  /** Re-fetch GET /api/system/info (keeps the last frame when unreachable). */
  refreshSystem: () => Promise<void>;
  /** Resolved theme mode driving both antd and html[data-theme]. */
  themeMode: ThemeMode;
  /** Persist the explicit choice (localStorage) — leaves OS-follow mode. */
  setThemeMode: (mode: ThemeMode) => void;
}

export const AppContext = createContext<AppContextValue>({
  appState: null,
  setAppState: () => undefined,
  refreshState: async () => null,
  connected: false,
  sys: null,
  refreshSystem: async () => undefined,
  themeMode: 'dark',
  setThemeMode: () => undefined,
});

export function useAppContext(): AppContextValue {
  return useContext(AppContext);
}
