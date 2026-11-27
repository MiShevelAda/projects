'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api, ApiError } from '@/lib/api';
import { mmss, formatDuration } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import type { Debrief, Rating, Timeline as TimelineData, TranscriptLine } from '@/lib/types';
import { Alert, CopyButton, ErrorState, ProgressBar, Skeleton } from '../ui';
import { MomentCard } from './MomentCard';
import { Timeline } from './Timeline';
import { Transcript } from './Transcript';

const TOPIC_ORDER = ['Negative', 'Mixed', 'Positive'] as const;

function Section({ title, children, id }: { title: string; children: ReactNode; id?: string }) {
  return (
    <section className="mt-14" aria-labelledby={`${id ?? title}-h`}>
      <h2 id={`${id ?? title}-h`} className="h2 mb-6">
        {title}
      </h2>
      {children}
    </section>
  );
}

export function UsefulnessQuestion({ callId }: { callId: string }) {
  const { t } = useI18n();
  const [score, setScore] = useState<number | null>(null);
  const [comment, setComment] = useState('');
  const [sent, setSent] = useState(false);
  const [error, setError] = useState(false);

  async function send(n: number) {
    setScore(n);
    setError(false);
    try {
      await api.callFeedback(callId, n, comment || undefined);
      setSent(true);
    } catch {
      setError(true);
    }
  }
  return (
    <div className="card mx-auto max-w-xl p-5 text-center">
      <h3 id="useful-h" className="text-lg">
        {t('debrief.usefulnessTitle')}
      </h3>
      <p className="mt-1 text-sm text-muted">{t('debrief.usefulnessScale')}</p>
      <div role="group" aria-labelledby="useful-h" className="mt-4 flex justify-center gap-2">
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            type="button"
            aria-pressed={score === n}
            aria-label={t('debrief.usefulnessScore', { n })}
            onClick={() => send(n)}
            className={`btn w-12 border px-0 ${score === n ? 'border-night bg-night text-white' : 'border-[#8A8C90] hover:bg-mist'}`}
          >
            {n}
          </button>
        ))}
      </div>
      <label htmlFor="call-comment" className="label mt-4 text-left">
        {t('debrief.comment')}
      </label>
      <textarea
        id="call-comment"
        className="input"
        rows={2}
        maxLength={500}
        value={comment}
        onChange={(e) => setComment(e.target.value)}
      />
      {score !== null && comment && (
        <button type="button" className="btn-secondary mt-2" onClick={() => send(score)}>
          {t('common.save')}
        </button>
      )}
      <p aria-live="polite" className="mt-3 min-h-[20px] text-sm text-[#14543A]">
        {sent ? t('debrief.usefulnessThanks') : ''}
      </p>
      {error && <p role="alert" className="text-sm font-medium text-coral-deep">{t('debrief.rateError')}</p>}
    </div>
  );
}

export function DebriefView({
  callId,
  counterpart,
  onDelete,
}: {
  callId: string;
  counterpart: string | null;
  onDelete: () => void;
}) {
  const { t } = useI18n();
  const [debrief, setDebrief] = useState<Debrief | null>(null);
  const [transcript, setTranscript] = useState<TranscriptLine[] | null>(null);
  const [timeline, setTimeline] = useState<TimelineData | null>(null);
  const [error, setError] = useState(false);
  const [justRevealed, setJustRevealed] = useState(false);
  const videos = useRef(new Map<string, HTMLVideoElement>());
  const revealRef = useRef<HTMLDivElement>(null);

  const revealedNow = !!debrief && (debrief.revealed || !debrief.eval_mode);

  const loadDebrief = useCallback(async () => {
    const d = await api.debrief(callId);
    setDebrief(d);
    return d;
  }, [callId]);

  const loadExtras = useCallback(async () => {
    const [tr, tl] = await Promise.all([api.transcript(callId), api.timeline(callId)]);
    setTranscript(tr);
    setTimeline(tl);
  }, [callId]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const d = await api.debrief(callId);
        if (!alive) return;
        setDebrief(d);
        if (d.revealed || !d.eval_mode) await loadExtras();
      } catch {
        if (alive) setError(true);
      }
    })();
    return () => {
      alive = false;
    };
  }, [callId, loadExtras]);

  useEffect(() => {
    if (justRevealed) revealRef.current?.focus();
  }, [justRevealed]);

  const revealedRef = useRef(false);
  revealedRef.current = revealedNow;

  const onRate = useCallback(
    (momentId: string) => async (rating: Rating, comment: string) => {
      try {
        await api.feedback(momentId, rating, comment || undefined);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409 && e.detail === 'already_revealed') {
          // Revealed elsewhere: show the revealed debrief. The card locks itself and shows no error.
          const d = await loadDebrief().catch(() => null);
          if (d && !revealedRef.current) await loadExtras().catch(() => undefined);
        }
        throw e;
      }
      setDebrief((d) => (d ? { ...d, moments: d.moments.map((m) => (m.id === momentId ? { ...m, rating } : m)) } : d));
      const d = await loadDebrief().catch(() => null);
      if (d && (d.revealed || !d.eval_mode) && !revealedRef.current) {
        await loadExtras().catch(() => undefined);
        if (d.eval_mode) setJustRevealed(true);
      }
    },
    [loadDebrief, loadExtras],
  );

  const goToMoment = useCallback((id: string) => {
    const el = document.getElementById(`moment-${id}`);
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const v = videos.current.get(id);
    if (v) {
      try {
        v.currentTime = 0;
        void v.play()?.catch(() => undefined);
      } catch {
        /* the clip may not be loaded yet */
      }
    } else {
      el?.focus({ preventScroll: true });
    }
  }, []);

  const registerVideo = useCallback((id: string, el: HTMLVideoElement | null) => {
    if (el) videos.current.set(id, el);
    else videos.current.delete(id);
  }, []);

  const ratedCount = useMemo(() => debrief?.moments.filter((m) => m.rating).length ?? 0, [debrief]);

  if (error) {
    return <ErrorState message={t('debrief.loadError')} retryLabel={t('common.retry')} onRetry={() => window.location.reload()} />;
  }
  if (!debrief) {
    return (
      <div aria-busy="true" className="space-y-4">
        <Skeleton className="h-16" />
        <Skeleton className="h-64" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  const evalPending = debrief.eval_mode && !debrief.revealed;
  const total = debrief.moments.length;

  return (
    <div>
      <div className="text-center text-sm text-muted">
        {formatDuration(debrief.duration_s)} · {t(`debrief.quality.${debrief.quality.video}`)}
      </div>
      {debrief.quality.notes.length > 0 && (
        <details className="mx-auto mt-3 max-w-xl text-sm">
          <summary className="flex min-h-touch cursor-pointer items-center justify-center text-muted underline underline-offset-4">
            {t('debrief.qualityNotes')}
          </summary>
          <ul className="list-disc space-y-1 pl-5 text-muted">
            {debrief.quality.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </details>
      )}

      {evalPending ? (
        <div className="mx-auto mt-8 max-w-xl">
          <Alert tone="info">
            <strong className="font-medium">{t('debrief.evalBanner')}</strong>
          </Alert>
          <div className="mt-4">
            <ProgressBar value={total ? ratedCount / total : 0} label={t('debrief.evalProgressLabel')} />
            <p className="mt-2 text-center text-sm text-muted" aria-live="polite">
              {t('debrief.evalProgress', { done: ratedCount, total })}
            </p>
          </div>
        </div>
      ) : (
        <>
          {justRevealed && (
            <div ref={revealRef} tabIndex={-1} className="mx-auto mt-8 max-w-xl outline-none">
              <Alert tone="success">
                <strong className="font-medium">{t('debrief.revealedTitle')}</strong>
                <span className="block">{t('debrief.revealedBody')}</span>
              </Alert>
            </div>
          )}
          <Section title={t('debrief.summaryTitle')} id="summary">
            <p className="mx-auto max-w-2xl text-center text-lg leading-snug">{debrief.summary}</p>
            {debrief.caveats.length > 0 && (
              <div className="mx-auto mt-6 max-w-2xl rounded bg-mist p-4">
                <p className="text-sm font-medium">{t('debrief.caveatsTitle')}</p>
                <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-muted">
                  {debrief.caveats.map((c, i) => (
                    <li key={i}>{c}</li>
                  ))}
                </ul>
              </div>
            )}
          </Section>

          {debrief.point_to_check && (
            <Section title={t('debrief.pointTitle')} id="point">
              <div className="card mx-auto max-w-2xl p-5">
                <p className="text-sm text-muted">{t('debrief.pointAt', { time: mmss(debrief.point_to_check.at_s) })}</p>
                <p className="mt-1 text-lg leading-snug">{debrief.point_to_check.text}</p>
                <div className="mt-4">
                  <CopyButton text={debrief.point_to_check.text} label={t('common.copy')} copiedLabel={t('common.copied')} />
                </div>
              </div>
            </Section>
          )}
        </>
      )}

      <Section title={evalPending ? t('debrief.momentsTitleEval') : t('debrief.momentsTitle')} id="moments">
        {total === 0 ? (
          <p className="text-center text-muted">{t('debrief.noMoments')}</p>
        ) : (
          <div className="space-y-5">
            {debrief.moments.map((m, i) => (
              <MomentCard
                key={m.id}
                moment={m}
                index={i}
                revealed={revealedNow}
                evalMode={debrief.eval_mode}
                onRate={onRate(m.id)}
                registerVideo={registerVideo}
              />
            ))}
          </div>
        )}
      </Section>

      {revealedNow && (
        <>
          {timeline && (
            <Section title={t('debrief.timelineTitle')} id="timeline">
              <p className="mb-4 text-center text-sm text-muted">{t('debrief.timelineHelp')}</p>
              <Timeline data={timeline} onSeek={goToMoment} />
            </Section>
          )}

          {debrief.topics.length > 0 && (
            <Section title={t('debrief.topicsTitle')} id="topics">
              <p className="mb-4 text-center text-sm text-muted">{t('debrief.topicsHelp')}</p>
              <ul className="mx-auto max-w-2xl space-y-4">
                {debrief.topics.map((tp, i) => (
                  <li key={i}>
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="font-medium">{tp.topic}</span>
                      <span className="text-sm text-muted">{t(`debrief.topicLabels.${tp.label}`)}</span>
                    </div>
                    <div className="mt-1 flex gap-1" role="img" aria-label={`${tp.topic}: ${t(`debrief.topicLabels.${tp.label}`)}`}>
                      {TOPIC_ORDER.map((seg) => (
                        <span
                          key={seg}
                          className={`h-2.5 flex-1 rounded-sm ${
                            seg === tp.label ? (seg === 'Negative' ? 'bg-coral-deep' : seg === 'Positive' ? 'bg-brand' : 'bg-ink') : 'bg-[#D9DADC]'
                          }`}
                        />
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {debrief.next_questions.length > 0 && (
            <Section title={t('debrief.nextTitle')} id="next">
              <ul className="mx-auto max-w-2xl space-y-3">
                {debrief.next_questions.map((q, i) => (
                  <li key={i} className="card flex flex-wrap items-center justify-between gap-3 p-4">
                    <span className="min-w-0 flex-1 basis-60">{q}</span>
                    <CopyButton text={q} label={t('common.copy')} copiedLabel={t('common.copied')} />
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {transcript && (
            <Section title={t('debrief.transcriptTitle')} id="transcript">
              <Transcript lines={transcript} counterpart={counterpart} onGoToMoment={goToMoment} />
            </Section>
          )}

          <div className="mt-14">
            <UsefulnessQuestion callId={callId} />
          </div>
        </>
      )}

      <div className="mt-10 flex flex-wrap justify-center gap-3">
        {revealedNow && (
          <a className="btn-secondary" href={`/api/calls/${callId}/export.json`} download>
            {t('debrief.export')}
          </a>
        )}
        <button type="button" className="btn-secondary border-coral-deep text-[#7A2111]" onClick={onDelete}>
          {t('debrief.deleteButton')}
        </button>
      </div>

      <p className="mt-12 border-t border-line pt-6 text-center text-sm text-muted">
        <strong className="font-medium text-ink">{t('debrief.footer')}</strong>.{' '}
        <Link href="/how-it-works" className="inline-flex min-h-touch items-center text-brand underline underline-offset-4">
          {t('debrief.footerLink')}
        </Link>
      </p>
    </div>
  );
}
