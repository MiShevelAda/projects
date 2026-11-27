'use client';

import { mmss } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import type { Timeline as TimelineData } from '@/lib/types';

const W = 640;
const H = 200;
const PAD = { l: 12, r: 12, t: 34, b: 28 };

export function seriesPoints(series: { t: number; v: number }[], duration: number): string {
  if (series.length === 0 || duration <= 0) return '';
  const vs = series.map((p) => p.v);
  const min = Math.min(...vs);
  const max = Math.max(...vs);
  const span = max - min || 1;
  const iw = W - PAD.l - PAD.r;
  const ih = H - PAD.t - PAD.b;
  return series
    .map((p) => {
      const x = PAD.l + (Math.min(Math.max(p.t, 0), duration) / duration) * iw;
      const y = max === min ? PAD.t + ih / 2 : PAD.t + (1 - (p.v - min) / span) * ih;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
}

export function Timeline({ data, onSeek }: { data: TimelineData; onSeek: (momentId: string) => void }) {
  const { t } = useI18n();
  const d = data.duration_s || 1;
  const iw = W - PAD.l - PAD.r;
  const xOf = (s: number) => PAD.l + (Math.min(Math.max(s, 0), d) / d) * iw;
  const ticks = [0, d / 2, d];

  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="group" aria-label={t('debrief.timelineAlt', { n: data.moments.length })}>
        <rect x="0" y="0" width={W} height={H} fill="#F4F4F4" />
        <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} stroke="#8A8C90" />
        {ticks.map((s, i) => (
          <g key={i}>
            <line x1={xOf(s)} x2={xOf(s)} y1={H - PAD.b} y2={H - PAD.b + 5} stroke="#8A8C90" />
            <text x={xOf(s)} y={H - 8} fontSize="12" fill="#5C5E62" textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'}>
              {mmss(s)}
            </text>
          </g>
        ))}
        <polyline fill="none" stroke="#3E6AE1" strokeWidth="2.5" strokeLinejoin="round" points={seriesPoints(data.text_sentiment, d)} />
        <polyline
          fill="none"
          stroke="#B3301A"
          strokeWidth="2.5"
          strokeLinejoin="round"
          strokeDasharray="7 4"
          points={seriesPoints(data.nonverbal, d)}
        />
        {data.moments.map((m) => {
          const x = xOf(m.t);
          const label = t('debrief.timelineMarker', { time: mmss(m.t) });
          return (
            <g
              key={m.id}
              role="button"
              tabIndex={0}
              aria-label={label}
              className="cursor-pointer outline-none [&:focus-visible>rect]:stroke-brand [&:focus-visible>rect]:stroke-2"
              onClick={() => onSeek(m.id)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSeek(m.id);
                }
              }}
            >
              <rect x={x - 22} y={0} width={44} height={H - PAD.b} fill="transparent" stroke="transparent" />
              <line x1={x} x2={x} y1={20} y2={H - PAD.b} stroke="#171A20" strokeWidth="1" strokeDasharray="2 3" />
              <circle cx={x} cy={16} r="8" fill="#171A20" />
            </g>
          );
        })}
      </svg>
      <figcaption className="mt-3 flex flex-wrap justify-center gap-x-6 gap-y-1 text-sm">
        <span className="inline-flex items-center gap-2">
          <svg width="28" height="8" aria-hidden="true">
            <line x1="0" x2="28" y1="4" y2="4" stroke="#3E6AE1" strokeWidth="3" />
          </svg>
          {t('debrief.timelineWords')}
        </span>
        <span className="inline-flex items-center gap-2">
          <svg width="28" height="8" aria-hidden="true">
            <line x1="0" x2="28" y1="4" y2="4" stroke="#B3301A" strokeWidth="3" strokeDasharray="7 4" />
          </svg>
          {t('debrief.timelineSignal')}
        </span>
      </figcaption>
    </figure>
  );
}
