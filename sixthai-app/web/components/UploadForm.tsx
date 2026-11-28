'use client';

import { useRouter } from 'next/navigation';
import { useRef, useState, type DragEvent } from 'react';
import { api, ApiError } from '@/lib/api';
import { formatBytes } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import type { Consent } from '@/lib/types';
import { uploadFile, isAllowedFile } from '@/lib/uploader';
import { allConsented, ConsentCheckboxes } from './ConsentCheckboxes';
import { AppShell } from './Shell';
import { Alert, ProgressBar } from './ui';

const MAX_BYTES = 2048 * 1024 * 1024;

type Phase = 'idle' | 'creating' | 'uploading' | 'starting' | 'failed';

export function UploadForm() {
  const { t } = useI18n();
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [language, setLanguage] = useState<'auto' | 'en' | 'de'>('auto');
  const [consent, setConsent] = useState<Consent>({ informed: false, external_party: false, terms: false });
  const [phase, setPhase] = useState<Phase>('idle');
  const [progress, setProgress] = useState({ fraction: 0, done: 0, total: 0 });
  const [error, setError] = useState<string | null>(null);
  const [callId, setCallId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  const busy = phase === 'creating' || phase === 'uploading' || phase === 'starting';
  const ready = !!file && allConsented(consent) && !busy;

  function pick(f: File | undefined | null) {
    setFileError(null);
    if (!f) return;
    if (!isAllowedFile(f.name)) {
      setFileError(t('upload.badType'));
      return;
    }
    if (f.size > MAX_BYTES) {
      setFileError(t('upload.errors.too_large'));
      return;
    }
    setFile(f);
    setCallId(null);
    setPhase('idle');
    setError(null);
    if (!title) setTitle(f.name.replace(/\.[^.]+$/, '').slice(0, 120));
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    pick(e.dataTransfer.files?.[0]);
  }

  function explain(e: unknown): string {
    if (e instanceof ApiError) {
      if (e.status === 0) return t('common.network');
      if (e.detail === 'consent_required') return t('upload.errors.consent_required');
      if (e.status === 429) return t(e.detail === 'too_many_jobs' ? 'upload.errors.too_many_jobs' : 'upload.errors.daily_limit');
      if (e.status === 413) {
        if (e.detail === 'quota_exceeded') return t('upload.errors.quota_exceeded');
        if (e.detail === 'media_too_long') return t('upload.errors.media_too_long');
        if (e.detail === 'resolution_too_large') return t('upload.errors.resolution_too_large');
        return t('upload.errors.too_large');
      }
      if (e.status === 415) {
        if (e.detail === 'no_audio') return t('upload.errors.no_audio');
        return t('upload.errors.not_media');
      }
    }
    return t('upload.errors.generic');
  }

  async function submit() {
    if (!file || !ready) return;
    setError(null);
    try {
      let id = callId;
      if (!id) {
        setPhase('creating');
        const created = await api.createCall(title.trim() || file.name, language, consent);
        id = created.id;
        setCallId(id);
      }
      setPhase('uploading');
      await uploadFile(id, file, {
        onProgress: (fraction, done, total) => setProgress({ fraction, done, total }),
      });
      setPhase('starting');
      await api.process(id);
      router.push(`/calls/${id}`);
    } catch (e) {
      setPhase('failed');
      setError(explain(e));
    }
  }

  const label =
    phase === 'creating'
      ? t('upload.starting')
      : phase === 'uploading'
        ? t('upload.uploading', { done: progress.done, total: progress.total })
        : phase === 'starting'
          ? t('upload.finishing')
          : callId
            ? t('upload.resume')
            : t('upload.button');

  return (
    <AppShell>
      <div className="page">
        <h1 className="h1">{t('upload.title')}</h1>
        <p className="lead">{t('upload.subtitle')}</p>

        <form
          className="mt-10 space-y-8"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={`rounded border-2 border-dashed px-4 py-10 text-center ${
              dragging ? 'border-brand bg-[#EEF2FC]' : 'border-[#8A8C90] bg-mist'
            }`}
          >
            {file ? (
              <p className="break-all font-medium">
                {file.name} <span className="font-normal text-muted">({formatBytes(file.size)})</span>
              </p>
            ) : (
              <p className="font-medium">{t('upload.dropTitle')}</p>
            )}
            <p className="mt-1 text-sm text-muted">{t('upload.dropOr')}</p>
            <input
              ref={inputRef}
              id="file"
              data-testid="file-input"
              type="file"
              accept=".mp4,.mov,.webm,.mkv,.m4a,.mp3,.wav,video/*,audio/*"
              className="sr-only"
              disabled={busy}
              onChange={(e) => pick(e.target.files?.[0])}
            />
            <label htmlFor="file" className="btn-secondary mt-2 cursor-pointer has-[:disabled]:opacity-50 focus-within:outline">
              {file ? t('upload.replace') : t('upload.choose')}
            </label>
            {fileError && (
              <p role="alert" className="mt-3 text-sm font-medium text-coral-deep">
                {fileError}
              </p>
            )}
          </div>

          <div className="grid gap-5 sm:grid-cols-2">
            <div>
              <label htmlFor="title" className="label">
                {t('upload.titleLabel')}
              </label>
              <input
                id="title"
                className="input"
                value={title}
                maxLength={120}
                placeholder={t('upload.titlePlaceholder')}
                onChange={(e) => setTitle(e.target.value)}
                disabled={busy}
              />
            </div>
            <div>
              <label htmlFor="language" className="label">
                {t('upload.languageLabel')}
              </label>
              <select
                id="language"
                className="input"
                value={language}
                onChange={(e) => setLanguage(e.target.value as 'auto' | 'en' | 'de')}
                disabled={busy}
              >
                <option value="auto">{t('upload.langAuto')}</option>
                <option value="en">{t('upload.langEn')}</option>
                <option value="de">{t('upload.langDe')}</option>
              </select>
            </div>
          </div>

          <ConsentCheckboxes value={consent} onChange={setConsent} disabled={busy || !!callId} />

          {error && (
            <Alert>
              {error}
              {phase === 'failed' && callId ? ` ${t('upload.failed')}` : ''}
            </Alert>
          )}

          {(phase === 'uploading' || phase === 'starting') && (
            <div>
              <ProgressBar value={phase === 'starting' ? 1 : progress.fraction} label={t('upload.progressLabel')} />
              <p className="mt-2 text-center text-sm text-muted" aria-live="polite">
                {label}
              </p>
            </div>
          )}

          <div className="text-center">
            <button type="submit" className="btn-primary w-full sm:w-auto sm:min-w-[260px]" disabled={!ready}>
              {label}
            </button>
            {!ready && !busy && <p className="mt-3 text-sm text-muted">{t('upload.buttonHelp')}</p>}
          </div>
        </form>
      </div>
    </AppShell>
  );
}
