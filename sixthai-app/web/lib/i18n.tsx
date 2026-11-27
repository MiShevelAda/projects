'use client';

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import { LANG_COOKIE, LANGS, dictionaries, isLang, translate, translateList, type Lang } from './i18n-core';

export { LANG_COOKIE, LANGS, dictionaries, isLang, translate, translateList };
export type { Lang };

export function writeLangCookie(lang: Lang) {
  try {
    document.cookie = `${LANG_COOKIE}=${lang}; path=/; max-age=31536000; SameSite=Lax`;
  } catch {
    /* cookies blocked */
  }
}

interface I18nValue {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (key: string, vars?: Record<string, string | number>) => string;
  list: <T = string>(key: string) => T[];
}

const Ctx = createContext<I18nValue | null>(null);

export function I18nProvider({ initial = 'en', children }: { initial?: Lang; children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initial);
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    writeLangCookie(l);
    if (typeof document !== 'undefined') document.documentElement.lang = l;
  }, []);
  const value = useMemo<I18nValue>(
    () => ({
      lang,
      setLang,
      t: (key, vars) => translate(lang, key, vars),
      list: <T,>(key: string) => translateList<T>(lang, key),
    }),
    [lang, setLang],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useI18n(): I18nValue {
  const v = useContext(Ctx);
  if (!v) throw new Error('useI18n outside I18nProvider');
  return v;
}
