'use client';

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api, ApiError, onUnauthorized } from './api';
import { isLang, useI18n, type Lang } from './i18n';
import type { Settings, User } from './types';

interface AuthValue {
  user: User | null;
  loading: boolean;
  /** True after a request answered 401 while signed in. Cleared by the next login or signup. */
  sessionExpired: boolean;
  login: (email: string, password: string) => Promise<User>;
  signup: (email: string, password: string, invite: string) => Promise<User>;
  logout: () => Promise<void>;
  /** Saves the language to the account. Safe to call when logged out. */
  persistLanguage: (lang: Lang) => Promise<void>;
}

const Ctx = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const { setLang, lang } = useI18n();
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);
  const userRef = useRef<User | null>(null);
  userRef.current = user;
  const langRef = useRef(lang);
  langRef.current = lang;

  // The account's saved language wins once, right after the session is known.
  const adoptAccountLanguage = useCallback(async () => {
    try {
      const s = await api.getSettings();
      if (isLang(s.language) && s.language !== langRef.current) setLang(s.language);
    } catch {
      /* settings are optional here */
    }
  }, [setLang]);

  useEffect(() => {
    let alive = true;
    api
      .me()
      .then(async (u) => {
        if (!alive) return;
        setUser(u);
        await adoptAccountLanguage();
      })
      .catch(() => undefined)
      .finally(() => alive && setLoading(false));
    onUnauthorized(() => {
      if (userRef.current) setSessionExpired(true);
      setUser(null);
    });
    return () => {
      alive = false;
      onUnauthorized(null);
    };
  }, [adoptAccountLanguage]);

  const login = useCallback(
    async (email: string, password: string) => {
      const u = await api.login(email, password);
      setSessionExpired(false);
      setUser(u);
      await adoptAccountLanguage();
      return u;
    },
    [adoptAccountLanguage],
  );

  const signup = useCallback(async (email: string, password: string, invite: string) => {
    const u = await api.signup(email, password, invite);
    setSessionExpired(false);
    setUser(u);
    // A new account takes the language chosen while signing up.
    try {
      const s = await api.getSettings();
      await api.putSettings({ ...s, language: langRef.current });
    } catch {
      /* the cookie still holds the choice */
    }
    return u;
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setUser(null);
    }
  }, []);

  const persistLanguage = useCallback(async (l: Lang) => {
    try {
      const s: Settings = await api.getSettings();
      if (s.language !== l) await api.putSettings({ ...s, language: l });
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
    }
  }, []);

  const value = useMemo(
    () => ({ user, loading, sessionExpired, login, signup, logout, persistLanguage }),
    [user, loading, sessionExpired, login, signup, logout, persistLanguage],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthValue {
  const v = useContext(Ctx);
  if (!v) throw new Error('useAuth outside AuthProvider');
  return v;
}
