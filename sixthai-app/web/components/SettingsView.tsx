'use client';

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { LANGS, useI18n, type Lang } from '@/lib/i18n';
import type { Settings } from '@/lib/types';
import { ChangePasswordForm } from './ChangePasswordForm';
import { AppShell } from './Shell';
import { Alert, ErrorState, Modal, Skeleton } from './ui';

const RETENTION: Settings['retention_days'][] = [7, 30, 90];
const LANG_NAMES: Record<Lang, string> = { en: 'English', de: 'Deutsch' };

export function SettingsView() {
  const { t, lang, setLang } = useI18n();
  const { user } = useAuth();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [saved, setSaved] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [deleted, setDeleted] = useState(false);
  const [busy, setBusy] = useState(false);

  function load() {
    setLoadError(false);
    api
      .getSettings()
      .then(setSettings)
      .catch(() => setLoadError(true));
  }
  useEffect(load, []);

  async function save(next: Settings) {
    setSaveError(false);
    setSaved(false);
    const prev = settings;
    setSettings(next);
    try {
      await api.putSettings(next);
      setSaved(true);
    } catch {
      setSettings(prev);
      setSaveError(true);
    }
  }

  async function wipe() {
    setBusy(true);
    try {
      await api.deleteAllData();
      setDeleted(true);
    } catch {
      setSaveError(true);
    } finally {
      setBusy(false);
      setConfirm(false);
    }
  }

  return (
    <AppShell>
      <div className="page">
        <h1 className="h1">{t('settings.title')}</h1>
        {user && (
          <p className="lead">
            {t('settings.account')}: {user.email}
          </p>
        )}
        <div className="mt-10 space-y-10">
          {loadError ? (
            <ErrorState message={t('settings.loadError')} onRetry={load} retryLabel={t('common.retry')} />
          ) : !settings ? (
            <div aria-busy="true" className="space-y-4">
              <Skeleton className="h-24" />
              <Skeleton className="h-24" />
            </div>
          ) : (
            <>
              {saveError && <Alert>{t('settings.saveError')}</Alert>}
              <fieldset>
                <legend className="text-lg font-medium">{t('settings.languageTitle')}</legend>
                <p className="mt-1 text-sm text-muted">{t('settings.languageHelp')}</p>
                <div className="mt-3 flex gap-3">
                  {LANGS.map((l) => (
                    <label
                      key={l}
                      className={`btn cursor-pointer border ${lang === l ? 'border-night bg-night text-white' : 'border-[#8A8C90] hover:bg-mist'} has-[:focus-visible]:outline has-[:focus-visible]:outline-[3px] has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-brand`}
                    >
                      <input
                        type="radio"
                        name="lang"
                        className="sr-only"
                        checked={lang === l}
                        onChange={() => {
                          setLang(l);
                          save({ ...settings, language: l });
                        }}
                      />
                      {LANG_NAMES[l]}
                    </label>
                  ))}
                </div>
              </fieldset>

              <fieldset>
                <legend className="text-lg font-medium">{t('settings.retentionTitle')}</legend>
                <p className="mt-1 text-sm text-muted">{t('settings.retentionHelp')}</p>
                <div className="mt-3 flex flex-wrap gap-3">
                  {RETENTION.map((d) => (
                    <label
                      key={d}
                      className={`btn cursor-pointer border ${settings.retention_days === d ? 'border-night bg-night text-white' : 'border-[#8A8C90] hover:bg-mist'} has-[:focus-visible]:outline has-[:focus-visible]:outline-[3px] has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-brand`}
                    >
                      <input
                        type="radio"
                        name="retention"
                        className="sr-only"
                        checked={settings.retention_days === d}
                        onChange={() => save({ ...settings, retention_days: d })}
                      />
                      {t('settings.days', { n: d })}
                    </label>
                  ))}
                </div>
              </fieldset>
              <p aria-live="polite" className="min-h-[20px] text-sm text-[#14543A]">
                {saved ? t('common.saved') : ''}
              </p>
            </>
          )}

          <ChangePasswordForm />

          <section className="rounded border border-coral-deep p-5">
            <h2 className="text-lg">{t('settings.dangerTitle')}</h2>
            <p className="mt-1 text-sm text-muted">{t('settings.dangerBody')}</p>
            {deleted && (
              <div className="mt-3">
                <Alert tone="success">{t('settings.dangerDone')}</Alert>
              </div>
            )}
            <button type="button" className="btn-danger mt-4" onClick={() => setConfirm(true)}>
              {t('settings.dangerButton')}
            </button>
          </section>
        </div>
      </div>
      {confirm && (
        <Modal title={t('settings.dangerConfirmTitle')} onClose={() => setConfirm(false)}>
          <p className="text-center text-muted">{t('settings.dangerBody')}</p>
          <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:justify-center">
            <button type="button" data-autofocus className="btn-secondary" onClick={() => setConfirm(false)}>
              {t('common.cancel')}
            </button>
            <button type="button" className="btn-danger" disabled={busy} onClick={wipe}>
              {t('settings.dangerConfirm')}
            </button>
          </div>
        </Modal>
      )}
    </AppShell>
  );
}
