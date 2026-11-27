'use client';

import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError } from '@/lib/api';
import { useI18n } from '@/lib/i18n';
import { STEPS, type CallDetail } from '@/lib/types';
import { DebriefView } from './debrief/DebriefView';
import { AppShell } from './Shell';
import { Alert, ErrorState, Modal, ProgressBar, Skeleton } from './ui';

const POLL_MS = Number(process.env.NEXT_PUBLIC_POLL_MS ?? 2000);
/** The backend waits up to 15 s for a running job to stop before it deletes. Give it room. */
export const DELETE_TIMEOUT_MS = Number(process.env.NEXT_PUBLIC_DELETE_TIMEOUT_MS ?? 30000);
const ACTIVE = new Set(['queued', 'processing', 'uploading', 'created']);

function Steps({ call }: { call: CallDetail }) {
  const { t } = useI18n();
  const idx = call.step ? STEPS.indexOf(call.step) : -1;
  return (
    <div className="mx-auto max-w-xl">
      <h2 className="h2">{t('call.stepsTitle')}</h2>
      <p className="mt-2 text-center text-sm text-muted">{t('call.stepsHelp')}</p>
      <div className="mt-6">
        <ProgressBar value={call.progress} label={t('call.stepsTitle')} />
        <p className="mt-2 text-center text-sm text-muted" aria-live="polite">
          {Math.round(call.progress * 100)}%
          {call.eta_s != null ? ` · ${call.eta_s < 60 ? t('call.etaSoon') : t('call.eta', { min: Math.ceil(call.eta_s / 60) })}` : ''}
        </p>
      </div>
      {call.status === 'queued' && <p className="mt-4 text-center text-muted">{t('call.queued')}</p>}
      <ol className="mt-6 space-y-1">
        {STEPS.map((s, i) => {
          const state = call.status === 'queued' || idx < 0 ? 'todo' : i < idx ? 'done' : i === idx ? 'active' : 'todo';
          return (
            <li
              key={s}
              aria-current={state === 'active' ? 'step' : undefined}
              className={`flex min-h-touch items-center gap-3 rounded px-3 ${state === 'active' ? 'bg-mist font-medium' : ''} ${
                state === 'todo' ? 'text-muted' : ''
              }`}
            >
              <span
                aria-hidden="true"
                className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs ${
                  state === 'done' ? 'border-ink bg-ink text-white' : state === 'active' ? 'border-brand bg-brand text-white' : 'border-[#8A8C90]'
                }`}
              >
                {state === 'done' ? '✓' : i + 1}
              </span>
              <span>{t(`call.steps.${s}`)}</span>
              <span className="sr-only">{state === 'done' ? ' (done)' : state === 'active' ? ' (in progress)' : ''}</span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function CounterpartPicker({ call, onDone }: { call: CallDetail; onDone: () => void }) {
  const { t } = useI18n();
  const [choice, setChoice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<'busy' | 'failed' | null>(null);
  const speakers = call.speakers ?? [];

  async function confirm() {
    if (!choice) return;
    setBusy(true);
    setError(null);
    try {
      await api.setCounterpart(call.id, choice);
      onDone();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 429 ? 'busy' : 'failed');
      setBusy(false);
    }
  }
  return (
    <div className="mx-auto max-w-xl">
      <h2 className="h2">{t('call.counterpartTitle')}</h2>
      <p className="mt-2 text-center text-muted">{t('call.counterpartBody')}</p>
      <fieldset className="mt-8 space-y-3">
        <legend className="sr-only">{t('call.counterpartTitle')}</legend>
        {speakers.map((s) => (
          <label
            key={s.label}
            className={`card block min-h-touch cursor-pointer p-4 ${choice === s.label ? 'border-2 border-brand bg-[#EEF2FC]' : 'hover:bg-mist'}`}
          >
            <span className="flex items-center gap-3">
              <input
                type="radio"
                name="counterpart"
                value={s.label}
                checked={choice === s.label}
                onChange={() => setChoice(s.label)}
                className="h-5 w-5 accent-brand"
              />
              <span className="font-medium">{t('call.speaker', { label: s.label })}</span>
              <span className="text-sm text-muted">{t('call.utterances', { n: s.utterance_count })}</span>
            </span>
            <ul className="mt-2 space-y-1 pl-8 text-sm text-muted">
              {s.sample_quotes.map((q, i) => (
                <li key={i}>&ldquo;{q}&rdquo;</li>
              ))}
            </ul>
          </label>
        ))}
      </fieldset>
      {error && (
        <div className="mt-4">
          <Alert>{error === 'busy' ? t('call.counterpartBusy') : t('call.counterpartError')}</Alert>
        </div>
      )}
      <div className="mt-6 text-center">
        <button type="button" className="btn-primary" disabled={!choice || busy} onClick={confirm}>
          {t('call.counterpartConfirm')}
        </button>
      </div>
    </div>
  );
}

export function CallView() {
  const { id } = useParams<{ id: string }>();
  const { t } = useI18n();
  const router = useRouter();
  const [call, setCall] = useState<CallDetail | null>(null);
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>('loading');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<'timeout' | 'failed' | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    try {
      const c = await api.getCall(id);
      if (!alive.current) return;
      setCall(c);
      setState('ok');
      if (ACTIVE.has(c.status)) timer.current = setTimeout(load, POLL_MS);
    } catch (e) {
      if (!alive.current) return;
      if (e instanceof ApiError && e.status === 404) setState('missing');
      else {
        setState((s) => (s === 'ok' ? s : 'error'));
        timer.current = setTimeout(load, POLL_MS * 3);
      }
    }
  }, [id]);

  useEffect(() => {
    alive.current = true;
    load();
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  async function doDelete() {
    setDeleting(true);
    setDeleteError(null);
    const ctl = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      ctl.abort();
    }, DELETE_TIMEOUT_MS);
    try {
      await api.deleteCall(id, ctl.signal);
      router.replace('/');
    } catch (e) {
      // 404: an earlier attempt already removed it.
      if (e instanceof ApiError && e.status === 404) {
        router.replace('/');
        return;
      }
      setDeleteError(timedOut ? 'timeout' : 'failed');
      setDeleting(false);
    } finally {
      clearTimeout(timer);
    }
  }

  return (
    <AppShell>
      <div className="page">
        <p className="mb-6">
          <Link href="/" className="inline-flex min-h-touch items-center text-sm text-brand underline underline-offset-4">
            ← {t('call.back')}
          </Link>
        </p>
        {state === 'loading' && (
          <div aria-busy="true" className="space-y-4">
            <Skeleton className="mx-auto h-10 w-72" />
            <Skeleton className="h-48" />
          </div>
        )}
        {state === 'error' && <ErrorState message={t('call.loadError')} retryLabel={t('common.retry')} onRetry={load} />}
        {state === 'missing' && <p className="text-center text-muted">{t('call.notFound')}</p>}
        {state === 'ok' && call && (
          <>
            <h1 className="h1 break-words">{call.title}</h1>
            <div className="mt-8">
              {(call.status === 'created' || call.status === 'uploading') && (
                <div className="mx-auto max-w-xl text-center">
                  <Alert tone="info">{t('call.notFinished')}</Alert>
                  <div className="mt-6 flex flex-wrap justify-center gap-3">
                    <Link href="/upload" className="btn-primary">
                      {t('call.uploadAgain')}
                    </Link>
                    <button type="button" className="btn-secondary" onClick={() => setConfirmDelete(true)}>
                      {t('debrief.deleteButton')}
                    </button>
                  </div>
                </div>
              )}
              {(call.status === 'queued' || call.status === 'processing') && (
                <>
                  <Steps call={call} />
                  <div className="mt-8 text-center">
                    <button type="button" className="btn-ghost text-sm" onClick={() => setConfirmDelete(true)}>
                      {t('debrief.deleteButton')}
                    </button>
                  </div>
                </>
              )}
              {call.status === 'awaiting_counterpart' && <CounterpartPicker call={call} onDone={load} />}
              {call.status === 'failed' && (
                <div className="mx-auto max-w-xl text-center">
                  <h2 className="h2">{t('call.failedTitle')}</h2>
                  <p className="mt-2 text-muted">{t('call.failedBody')}</p>
                  {call.error && (
                    <details className="mt-4 text-left text-sm">
                      <summary className="flex min-h-touch cursor-pointer items-center justify-center text-muted underline underline-offset-4">
                        {t('call.failedDetail')}
                      </summary>
                      <pre className="whitespace-pre-wrap rounded bg-mist p-3 text-xs">{call.error}</pre>
                    </details>
                  )}
                  <button type="button" className="btn-secondary mt-6" onClick={() => setConfirmDelete(true)}>
                    {t('debrief.deleteButton')}
                  </button>
                </div>
              )}
              {call.status === 'done' && <DebriefView callId={call.id} counterpart={call.counterpart} onDelete={() => setConfirmDelete(true)} />}
            </div>
          </>
        )}
      </div>
      {confirmDelete && (
        <Modal
          title={t('debrief.deleteTitle')}
          onClose={() => {
            if (!deleting) {
              setConfirmDelete(false);
              setDeleteError(null);
            }
          }}
        >
          <p className="text-center text-muted">{t('debrief.deleteBody')}</p>
          {deleting && (
            <p className="mt-4 text-center text-sm text-muted" role="status">
              {t('debrief.deleteSlow')}
            </p>
          )}
          {deleteError && (
            <div className="mt-4">
              <Alert>{deleteError === 'timeout' ? t('debrief.deleteTimeout') : t('debrief.deleteError')}</Alert>
            </div>
          )}
          <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:justify-center">
            <button
              type="button"
              data-autofocus
              className="btn-secondary"
              disabled={deleting}
              onClick={() => {
                setConfirmDelete(false);
                setDeleteError(null);
              }}
            >
              {t('common.cancel')}
            </button>
            <button type="button" className="btn-danger" disabled={deleting} aria-busy={deleting} onClick={doDelete}>
              {deleting && (
                <span aria-hidden="true" className="mr-2 inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
              )}
              {deleting ? t('debrief.deleting') : t('debrief.deleteConfirm')}
            </button>
          </div>
        </Modal>
      )}
    </AppShell>
  );
}
