'use client';

import { Fragment, useMemo, useState } from 'react';
import { mmss } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import type { TranscriptLine } from '@/lib/types';

function escapeRe(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function Highlight({ text, query }: { text: string; query: string }) {
  if (!query.trim()) return <>{text}</>;
  const parts = text.split(new RegExp(`(${escapeRe(query.trim())})`, 'gi'));
  return (
    <>
      {parts.map((p, i) =>
        i % 2 === 1 ? <mark key={i}>{p}</mark> : <Fragment key={i}>{p}</Fragment>,
      )}
    </>
  );
}

export function Transcript({
  lines,
  counterpart,
  onGoToMoment,
}: {
  lines: TranscriptLine[];
  counterpart: string | null;
  onGoToMoment: (id: string) => void;
}) {
  const { t } = useI18n();
  const [q, setQ] = useState('');
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return needle ? lines.filter((l) => l.text.toLowerCase().includes(needle)) : lines;
  }, [lines, q]);

  return (
    <div>
      <label htmlFor="tsearch" className="label">
        {t('debrief.searchLabel')}
      </label>
      <input
        id="tsearch"
        type="search"
        className="input"
        placeholder={t('debrief.searchPlaceholder')}
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      <p className="mt-2 min-h-[20px] text-sm text-muted" aria-live="polite">
        {q.trim() ? (shown.length ? t('debrief.searchCount', { n: shown.length }) : t('debrief.searchNone')) : ''}
      </p>
      <ol className="mt-2 max-h-[560px] space-y-1 overflow-y-auto rounded border border-line p-2" tabIndex={0} aria-label={t('debrief.transcriptTitle')}>
        {shown.map((l) => (
          <li
            key={l.index}
            data-testid="transcript-line"
            className={`rounded px-3 py-2 ${l.moment_id ? 'border-l-4 border-coral-deep bg-[#FDF1EE]' : 'border-l-4 border-transparent'}`}
          >
            <p className="text-xs text-muted">
              <span className="font-medium text-ink">{l.speaker}</span>
              {counterpart && l.speaker === counterpart ? ` (${t('debrief.counterpartTag')})` : ''} · {mmss(l.start_s)}
            </p>
            <p className="text-[15px]">
              <Highlight text={l.text} query={q} />
            </p>
            {l.moment_id && (
              <button type="button" className="btn-ghost -ml-3 text-sm text-[#7A2111]" onClick={() => onGoToMoment(l.moment_id!)}>
                {t('debrief.momentTag')}: {t('debrief.goToMoment')}
              </button>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
