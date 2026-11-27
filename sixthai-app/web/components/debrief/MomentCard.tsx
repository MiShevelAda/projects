'use client';

import { useEffect, useState } from 'react';
import { ApiError } from '@/lib/api';
import { mmss } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import type { Confidence, Moment, Rating } from '@/lib/types';

const CONF_SEGMENTS: Record<Confidence, number> = { high: 3, medium: 2, low: 1 };

export function ConfidenceBar({ level }: { level: Confidence }) {
  const { t } = useI18n();
  const n = CONF_SEGMENTS[level];
  return (
    <div className="flex items-center gap-3">
      <div
        role="img"
        aria-label={t('debrief.confidenceSegments', { level: t(`debrief.confidence.${level}`), n })}
        className="flex w-28 gap-1"
      >
        {[1, 2, 3].map((i) => (
          <span key={i} className={`h-2 flex-1 rounded-sm ${i <= n ? 'bg-ink' : 'bg-[#D0D1D2]'}`} />
        ))}
      </div>
      <span className="text-sm text-muted">{t('debrief.confidenceLabel', { level: t(`debrief.confidence.${level}`) })}</span>
    </div>
  );
}

export interface MomentCardProps {
  moment: Moment;
  index: number;
  /** True once the server has sent the detail fields (or eval mode is off). */
  revealed: boolean;
  evalMode: boolean;
  onRate: (rating: Rating, comment: string) => Promise<void>;
  registerVideo?: (id: string, el: HTMLVideoElement | null) => void;
}

const RATINGS: { value: Rating; key: string }[] = [
  { value: 'yes', key: 'common.yes' },
  { value: 'no', key: 'common.no' },
  { value: 'unsure', key: 'common.unsure' },
];

export function MomentCard({ moment, index, revealed, evalMode, onRate, registerVideo }: MomentCardProps) {
  const { t } = useI18n();
  const [comment, setComment] = useState('');
  const [savedComment, setSavedComment] = useState('');
  const [error, setError] = useState(false);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [lockedByServer, setLockedByServer] = useState(false);

  useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => setSaved(false), 2500);
    return () => clearTimeout(timer);
  }, [saved]);

  const flagged = revealed && !!moment.channels;
  const random = revealed && evalMode && !moment.channels;
  // In eval mode a rating is final once the details are shown. The server answers 409 `already_revealed` after that.
  const locked = (revealed && evalMode) || lockedByServer;

  async function rate(r: Rating) {
    setBusy(true);
    setError(false);
    try {
      await onRate(r, comment);
      setSavedComment(comment);
      setSaved(true);
    } catch (e) {
      // The debrief was revealed in the meantime (another tab, another device). Not an error for the user.
      if (e instanceof ApiError && e.status === 409 && e.detail === 'already_revealed') setLockedByServer(true);
      else setError(true);
    } finally {
      setBusy(false);
    }
  }

  const dirty = comment !== savedComment;
  const headingId = `moment-${moment.id}-h`;

  return (
    <article id={`moment-${moment.id}`} aria-labelledby={headingId} className="card scroll-mt-6 p-4 sm:p-6" data-testid="moment-card">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 id={headingId} className="text-base">
          {t('debrief.momentN', { n: index + 1 })}
        </h3>
        <p className="text-sm text-muted">
          <time>{t('debrief.momentTime', { start: mmss(moment.start_s), end: mmss(moment.end_s) })}</time>
        </p>
      </header>

      {random && (
        <p className="mt-3 inline-block rounded bg-mist px-2 py-1 text-xs font-medium uppercase tracking-wide text-ink">
          {t('debrief.randomLabel')}
        </p>
      )}

      {flagged && (
        <div className="mt-3 space-y-3" data-testid="moment-detail">
          <ul className="flex flex-wrap gap-2" aria-label="Channels">
            {moment.channels!.map((c) => (
              <li key={c} className="rounded-sm border border-ink px-2 py-1 text-xs font-medium uppercase tracking-wide">
                {t(`debrief.channels.${c}`)}
              </li>
            ))}
          </ul>
          {moment.confidence && <ConfidenceBar level={moment.confidence} />}
        </div>
      )}

      <blockquote className="mt-4 border-l-4 border-ink pl-4 text-lg leading-snug">{moment.quote}</blockquote>

      {(moment.before || moment.after) && (
        <dl className="mt-4 space-y-2 text-sm text-muted">
          {moment.before && (
            <div>
              <dt className="inline font-medium text-ink">{t('debrief.before')}: </dt>
              <dd className="inline">
                {moment.before.speaker}: {moment.before.text}
              </dd>
            </div>
          )}
          {moment.after && (
            <div>
              <dt className="inline font-medium text-ink">{t('debrief.after')}: </dt>
              <dd className="inline">
                {moment.after.speaker}: {moment.after.text}
              </dd>
            </div>
          )}
        </dl>
      )}

      {flagged && (moment.said || moment.showed) && (
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="rounded bg-mist p-3">
            <p className="text-xs font-medium uppercase tracking-wide text-muted">{t('debrief.said')}</p>
            <p className="mt-1 text-[15px]">{moment.said}</p>
          </div>
          <div className="rounded border-l-4 border-coral-deep bg-[#FDF1EE] p-3">
            <p className="text-xs font-medium uppercase tracking-wide text-[#7A2111]">{t('debrief.showed')}</p>
            <p className="mt-1 text-[15px]">{moment.showed}</p>
          </div>
        </div>
      )}

      {flagged && moment.cues && moment.cues.length > 0 && (
        <div className="mt-4">
          <p className="text-sm font-medium">{t('debrief.cues')}</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-muted">
            {moment.cues.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        </div>
      )}

      {moment.clip_url ? (
        <video
          ref={(el) => registerVideo?.(moment.id, el)}
          className="mt-4 aspect-video w-full max-w-lg rounded bg-night"
          controls
          preload="metadata"
          playsInline
          src={moment.clip_url}
          aria-label={t('debrief.clip')}
        />
      ) : null}

      <div className="mt-5 border-t border-line pt-4">
        <p id={`${moment.id}-q`} className="text-sm font-medium">
          {t('debrief.useful')}
        </p>
        <div role="group" aria-labelledby={`${moment.id}-q`} className="mt-2 grid grid-cols-3 gap-2 sm:flex">
          {RATINGS.map(({ value, key }) => (
            <button
              key={value}
              type="button"
              aria-pressed={moment.rating === value}
              disabled={busy || locked}
              onClick={() => rate(value)}
              className={`btn min-w-[88px] border ${
                moment.rating === value ? 'border-night bg-night text-white' : 'border-[#8A8C90] bg-white text-ink hover:bg-mist'
              }`}
            >
              {t(key)}
            </button>
          ))}
        </div>
        {locked ? (
          <p className="mt-4 text-sm text-muted" data-testid="rating-locked">
            <span className="font-medium text-ink">
              {moment.rating ? t('debrief.ratingYours', { answer: t(`common.${moment.rating}`) }) : t('debrief.ratingNone')}
            </span>{' '}
            {t('debrief.ratingLocked')}
          </p>
        ) : (
          <>
            <label htmlFor={`${moment.id}-c`} className="label mt-4">
              {t('debrief.comment')}
            </label>
            <textarea
              id={`${moment.id}-c`}
              className="input min-h-[88px]"
              maxLength={500}
              rows={2}
              value={comment}
              placeholder={t('debrief.commentPlaceholder')}
              onChange={(e) => {
                setComment(e.target.value);
                setSaved(false);
              }}
            />
            <div className="mt-2 flex flex-wrap items-center gap-3">
              {moment.rating && dirty && (
                <button type="button" className="btn-secondary" disabled={busy} onClick={() => rate(moment.rating!)}>
                  {t('debrief.saveComment')}
                </button>
              )}
              <span aria-live="polite" className="text-sm text-[#14543A]">
                {saved ? t('debrief.rated') : ''}
              </span>
              {error && (
                <span role="alert" className="text-sm font-medium text-coral-deep">
                  {t('debrief.rateError')}
                </span>
              )}
            </div>
          </>
        )}
      </div>
    </article>
  );
}
