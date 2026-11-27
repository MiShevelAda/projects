'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useI18n } from '@/lib/i18n';
import { PublicShell } from './Shell';
import { Alert } from './ui';

function safeNext(): string {
  if (typeof window === 'undefined') return '/';
  const n = new URLSearchParams(window.location.search).get('next');
  return n && n.startsWith('/') && !n.startsWith('//') ? n : '/';
}

export function AuthForm({ mode }: { mode: 'login' | 'signup' }) {
  const { t } = useI18n();
  const { user, login, signup } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [invite, setInvite] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    setExpired(new URLSearchParams(window.location.search).get('expired') === '1');
  }, []);

  useEffect(() => {
    if (user) router.replace(safeNext());
  }, [user, router]);

  function explain(e: unknown): string {
    if (e instanceof ApiError) {
      if (e.status === 0) return t('common.network');
      if (e.status === 429) return t('auth.errors.too_many');
      if (mode === 'signup') {
        if (e.detail === 'invite_invalid') return t('auth.errors.invite_invalid');
        if (e.status === 422) return t('auth.errors.short_password');
        // One message for every other refusal, so it never says whether the email has an account.
        if (e.status === 400 || e.status === 409) return t('auth.errors.signup_failed');
      } else if (e.status === 401) {
        return t('auth.errors.invalid_credentials');
      }
    }
    return t('auth.errors.generic');
  }

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    setError(null);
    if (mode === 'signup' && password.length < 10) {
      setError(t('auth.errors.short_password'));
      return;
    }
    setBusy(true);
    try {
      if (mode === 'login') await login(email.trim(), password);
      else await signup(email.trim(), password, invite.trim());
      router.replace(safeNext());
    } catch (e) {
      setError(explain(e));
      setBusy(false);
    }
  }

  const isLogin = mode === 'login';
  return (
    <PublicShell>
      <div className="mx-auto w-full max-w-sm px-4 py-14 sm:py-20">
        <h1 className="h1">{isLogin ? t('auth.loginTitle') : t('auth.signupTitle')}</h1>
        <p className="lead">{isLogin ? t('auth.loginSubtitle') : t('auth.signupSubtitle')}</p>
        <form onSubmit={submit} className="mt-10 space-y-5" noValidate>
          {expired && !error && <Alert tone="info">{t('auth.sessionExpired')}</Alert>}
          {error && <Alert>{error}</Alert>}
          <div>
            <label htmlFor="email" className="label">
              {t('auth.email')}
            </label>
            <input
              id="email"
              type="email"
              autoComplete="email"
              required
              className="input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="password" className="label">
              {t('auth.password')}
            </label>
            <input
              id="password"
              type="password"
              autoComplete={isLogin ? 'current-password' : 'new-password'}
              required
              minLength={isLogin ? undefined : 10}
              aria-describedby={isLogin ? undefined : 'pw-hint'}
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {!isLogin && (
              <p id="pw-hint" className="mt-1 text-sm text-muted">
                {t('auth.passwordHint')}
              </p>
            )}
          </div>
          {!isLogin && (
            <div>
              <label htmlFor="invite" className="label">
                {t('auth.inviteCode')}
              </label>
              <input
                id="invite"
                type="text"
                autoComplete="off"
                required
                className="input"
                value={invite}
                onChange={(e) => setInvite(e.target.value)}
              />
            </div>
          )}
          <button type="submit" className="btn-primary w-full" disabled={busy || !email || !password || (!isLogin && !invite)}>
            {isLogin ? t('auth.loginButton') : t('auth.signupButton')}
          </button>
        </form>
        <p className="mt-8 text-center text-sm text-muted">
          {isLogin ? t('auth.noAccount') : t('auth.haveAccount')}{' '}
          <Link href={isLogin ? '/signup' : '/login'} className="inline-flex min-h-touch items-center font-medium text-brand underline underline-offset-4">
            {isLogin ? t('nav.signup') : t('nav.login')}
          </Link>
        </p>
      </div>
    </PublicShell>
  );
}
