'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { formatDate, formatDuration } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import type { CallStatus, CallSummary } from '@/lib/types';
import { AppShell } from './Shell';
import { ErrorState, Skeleton } from './ui';

const BADGE: Record<CallStatus, string> = {
  created: 'bg-mist text-ink',
  uploading: 'bg-mist text-ink',
  queued: 'bg-mist text-ink',
  processing: 'bg-[#E6EDFC] text-[#1F3F94]',
  awaiting_counterpart: 'bg-[#FFE9A8] text-ink',
  done: 'bg-[#E3F3EA] text-[#14543A]',
  failed: 'bg-[#FBE4DF] text-[#7A2111]',
};

export function CallsList() {
  const { t, lang } = useI18n();
  const [calls, setCalls] = useState<CallSummary[] | null>(null);
  const [error, setError] = useState(false);

  const load = useCallback(() => {
    setError(false);
    api
      .listCalls()
      .then(setCalls)
      .catch(() => setError(true));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <AppShell>
      <div className="page">
        <h1 className="h1">{t('calls.title')}</h1>
        <div className="mt-6 flex justify-center">
          <Link href="/upload" className="btn-primary">
            {t('calls.newCall')}
          </Link>
        </div>
        <div className="mt-10">
          {error ? (
            <ErrorState message={t('calls.loadError')} onRetry={load} retryLabel={t('common.retry')} />
          ) : calls === null ? (
            <div className="space-y-3" aria-busy="true">
              <Skeleton className="h-20" />
              <Skeleton className="h-20" />
              <Skeleton className="h-20" />
            </div>
          ) : calls.length === 0 ? (
            <div className="rounded border border-dashed border-line px-6 py-14 text-center">
              <h2 className="text-xl">{t('calls.emptyTitle')}</h2>
              <p className="mx-auto mt-2 max-w-md text-muted">{t('calls.emptyBody')}</p>
              <Link href="/upload" className="btn-secondary mt-6">
                {t('calls.emptyCta')}
              </Link>
            </div>
          ) : (
            <ul className="space-y-3">
              {calls.map((c) => (
                <li key={c.id}>
                  <Link
                    href={`/calls/${c.id}`}
                    className="card flex min-h-[72px] flex-wrap items-center justify-between gap-3 px-4 py-3 hover:bg-mist"
                  >
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{c.title}</span>
                      <span className="block text-sm text-muted">
                        {formatDate(c.created_at, lang)}
                        {c.duration_s ? ` · ${formatDuration(c.duration_s)}` : ''}
                        {c.status === 'done'
                          ? ` · ${c.moment_count === 1 ? t('calls.momentsOne') : t('calls.momentsCount', { n: c.moment_count ?? 0 })}`
                          : ''}
                      </span>
                    </span>
                    <span className={`rounded px-2 py-1 text-xs font-medium ${BADGE[c.status]}`}>{t(`calls.status.${c.status}`)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </AppShell>
  );
}
