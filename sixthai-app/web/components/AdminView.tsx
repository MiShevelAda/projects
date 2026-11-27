'use client';

import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { api } from '@/lib/api';
import { useI18n } from '@/lib/i18n';
import type { AdminStats } from '@/lib/types';
import { AppShell } from './Shell';
import { Alert, ErrorState, Skeleton } from './ui';

function pct(v: number | null | undefined): string {
  return v == null ? '-' : `${Math.round(v * 100)}%`;
}

function asRows(data: unknown): Record<string, unknown>[] {
  if (Array.isArray(data)) return data.filter((x): x is Record<string, unknown> => !!x && typeof x === 'object');
  if (data && typeof data === 'object') {
    const inner = Object.values(data).find(Array.isArray);
    if (inner) return asRows(inner);
  }
  return [];
}

function Rows({ rows }: { rows: Record<string, unknown>[] }) {
  return (
    <ul className="space-y-2">
      {rows.map((r, i) => (
        <li key={i} className="card p-3 text-sm">
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            {Object.entries(r).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-muted">{k}</dt>
                <dd className="break-words">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd>
              </div>
            ))}
          </dl>
        </li>
      ))}
    </ul>
  );
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="card p-4 text-center">
      <p className="text-2xl font-medium">{value}</p>
      <p className="mt-1 text-sm text-muted">{label}</p>
    </div>
  );
}

export function AdminView() {
  const { t } = useI18n();
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [invites, setInvites] = useState<Record<string, unknown>[] | null>(null);
  const [failed, setFailed] = useState<Record<string, unknown>[] | null>(null);
  const [error, setError] = useState(false);
  const [maxUses, setMaxUses] = useState(5);
  const [days, setDays] = useState(14);
  const [newCode, setNewCode] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(false);
    Promise.all([api.adminStats(), api.adminInvites(), api.adminFailed()])
      .then(([s, i, f]) => {
        setStats(s);
        setInvites(asRows(i));
        setFailed(asRows(f));
      })
      .catch(() => setError(true));
  }, []);
  useEffect(load, [load]);

  async function create(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await api.adminCreateInvite(maxUses, days);
      setNewCode(r.code);
      setInvites(asRows(await api.adminInvites()));
    } catch {
      setError(true);
    }
  }

  const fb = stats?.feedback;
  return (
    <AppShell adminOnly>
      <div className="page-wide">
        <h1 className="h1">{t('admin.title')}</h1>
        <div className="mt-10 space-y-14">
          {error && <ErrorState message={t('admin.loadError')} onRetry={load} retryLabel={t('common.retry')} />}
          {!stats && !error && <Skeleton className="h-40" />}
          {stats && fb && (
            <section aria-labelledby="stats-h">
              <h2 id="stats-h" className="h2 mb-6">
                {t('admin.statsTitle')}
              </h2>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Stat label={t('admin.users')} value={stats.users} />
                <Stat label={t('admin.calls')} value={stats.calls} />
                <Stat label={t('admin.failed')} value={stats.failed_calls} />
                <Stat label={t('admin.avgProc')} value={stats.avg_processing_s_per_media_minute ?? '-'} />
                <Stat label={t('admin.rated')} value={fb.rated} />
                <Stat label={t('admin.nFlagged')} value={fb.n_flagged} />
                <Stat label={t('admin.nRandom')} value={fb.n_random} />
                <Stat label={t('admin.barMet')} value={fb.bar_met == null ? t('admin.barUnknown') : fb.bar_met ? t('admin.barYes') : t('admin.barNo')} />
                <Stat label={t('admin.usefulFlagged')} value={pct(fb.useful_rate_flagged)} />
                <Stat label={t('admin.usefulRandom')} value={pct(fb.useful_rate_random)} />
              </div>
              <div className="mt-6 grid gap-6 sm:grid-cols-2">
                <div>
                  <h3 className="text-base">{t('admin.byConfidence')}</h3>
                  <ul className="mt-2 text-sm">
                    {Object.entries(fb.by_confidence).map(([k, v]) => (
                      <li key={k} className="flex justify-between border-b border-line py-2">
                        <span>{t(`debrief.confidence.${k}`)}</span>
                        <span>{pct(v)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <h3 className="text-base">{t('admin.byChannel')}</h3>
                  <ul className="mt-2 text-sm">
                    {Object.entries(fb.by_channel).map(([k, v]) => (
                      <li key={k} className="flex justify-between border-b border-line py-2">
                        <span>{t(`debrief.channels.${k}`)}</span>
                        <span>{pct(v)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
              <p className="mt-6 text-center">
                <a className="btn-secondary" href="/api/admin/feedback.csv" download>
                  {t('admin.csv')}
                </a>
              </p>
            </section>
          )}

          <section aria-labelledby="inv-h">
            <h2 id="inv-h" className="h2 mb-6">
              {t('admin.invitesTitle')}
            </h2>
            <form onSubmit={create} className="mx-auto flex max-w-xl flex-wrap items-end gap-3">
              <div className="min-w-[120px] flex-1">
                <label htmlFor="max-uses" className="label">
                  {t('admin.maxUses')}
                </label>
                <input id="max-uses" className="input" type="number" min={1} max={1000} value={maxUses} onChange={(e) => setMaxUses(Number(e.target.value))} />
              </div>
              <div className="min-w-[120px] flex-1">
                <label htmlFor="exp-days" className="label">
                  {t('admin.expiresDays')}
                </label>
                <input id="exp-days" className="input" type="number" min={1} max={365} value={days} onChange={(e) => setDays(Number(e.target.value))} />
              </div>
              <button type="submit" className="btn-primary">
                {t('admin.createInvite')}
              </button>
            </form>
            {newCode && (
              <div className="mx-auto mt-4 max-w-xl">
                <Alert tone="success">
                  {t('admin.newCode')}: <code data-testid="new-invite" className="font-mono font-medium">{newCode}</code>
                </Alert>
              </div>
            )}
            <div className="mx-auto mt-6 max-w-xl">
              {invites && invites.length === 0 ? <p className="text-center text-muted">{t('admin.noInvites')}</p> : invites && <Rows rows={invites} />}
            </div>
          </section>

          <section aria-labelledby="fail-h">
            <h2 id="fail-h" className="h2 mb-6">
              {t('admin.failedTitle')}
            </h2>
            <div className="mx-auto max-w-xl">
              {failed && failed.length === 0 ? <p className="text-center text-muted">{t('admin.noFailed')}</p> : failed && <Rows rows={failed} />}
            </div>
          </section>
        </div>
      </div>
    </AppShell>
  );
}
