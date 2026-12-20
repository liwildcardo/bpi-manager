/**
 * React i18n context. Once the user picks a language it is persisted in
 * localStorage (the source of truth) and mirrored to the backend via
 * POST /api/language (see NavRail). A fresh browser without a stored choice is
 * seeded from `fleet.language` by FleetProvider on its first fleet-state load.
 */

import React, { createContext, useCallback, useContext, useMemo, useState } from 'react';
import { translations, type Lang } from './translations';

export type { Lang };

const STORAGE_KEY = 'bpi-vif-manager-lang';

function storedLang(): Lang | null {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'en' || saved === 'zh') return saved;
  } catch {
    /* localStorage unavailable */
  }
  return null;
}

export function loadLang(): Lang {
  return storedLang() ?? 'en';
}

/** True when the user already has an explicit stored language choice. */
export function hasStoredLang(): boolean {
  return storedLang() !== null;
}

export type TParams = Record<string, string | number>;

export interface I18nValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: string, params?: TParams) => string;
}

export const I18nContext = createContext<I18nValue>({
  lang: 'en',
  setLang: () => undefined,
  t: (key) => key,
});

function format(text: string, params?: TParams): string {
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (match, name: string) =>
    Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : match
  );
}

export function I18nProvider({ children }: { children: React.ReactNode }): JSX.Element {
  const [lang, setLangState] = useState<Lang>(loadLang);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* ignore */
    }
  }, []);

  const t = useCallback(
    (key: string, params?: TParams): string => {
      const entry = translations[key];
      if (!entry) return key;
      return format(entry[lang] ?? entry.en, params);
    },
    [lang]
  );

  const value = useMemo<I18nValue>(() => ({ lang, setLang, t }), [lang, setLang, t]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  return useContext(I18nContext);
}

/** Translate an SSE log event that carries {key, params} instead of prebuilt text. */
export function translateLogEvent(
  t: I18nValue['t'],
  event: { text?: string; key?: string; params?: TParams }
): string {
  if (event.text) return event.text;
  if (event.key) return t(event.key, event.params);
  return '';
}
