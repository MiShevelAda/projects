'use client';

import { useState, type FormEvent } from 'react';
import { api, ApiError } from '@/lib/api';
import { useI18n } from '@/lib/i18n';
import { Alert } from './ui';

export const MIN_PASSWORD = 10;

export function ChangePasswordForm() {
  const { t } = useI18n();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function explain(e: unknown): string {
    if (e instanceof ApiError) {
      if (e.status === 0) return t('common.network');
      if (e.status === 401 && e.detail === 'invalid_credentials') return t('settings.password.wrong');
      if (e.status === 429) return t('settings.password.tooMany');
      if (e.status === 422) return t('settings.password.short');
    }
    return t('settings.password.error');
  }

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    setDone(false);
    setError(null);
    if (next.length < MIN_PASSWORD) {
      setError(t('settings.password.short'));
      return;
    }
    setBusy(true);
    try {
      await api.changePassword(current, next);
      setCurrent('');
      setNext('');
      setDone(true);
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="password-h">
      <h2 id="password-h" className="text-lg font-medium">
        {t('settings.password.title')}
      </h2>
      <p className="mt-1 text-sm text-muted">{t('settings.password.help')}</p>
      <form onSubmit={submit} className="mt-4 max-w-sm space-y-4" noValidate>
        {error && <Alert>{error}</Alert>}
        {done && <Alert tone="success">{t('settings.password.done')}</Alert>}
        <div>
          <label htmlFor="pw-current" className="label">
            {t('settings.password.current')}
          </label>
          <input
            id="pw-current"
            type="password"
            autoComplete="current-password"
            required
            className="input"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </div>
        <div>
          <label htmlFor="pw-new" className="label">
            {t('settings.password.next')}
          </label>
          <input
            id="pw-new"
            type="password"
            autoComplete="new-password"
            required
            minLength={MIN_PASSWORD}
            aria-describedby="pw-new-hint"
            className="input"
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
          <p id="pw-new-hint" className="mt-1 text-sm text-muted">
            {t('settings.password.hint')}
          </p>
        </div>
        <button type="submit" className="btn-secondary" disabled={busy || !current || !next}>
          {busy ? t('settings.password.saving') : t('settings.password.button')}
        </button>
      </form>
    </section>
  );
}
