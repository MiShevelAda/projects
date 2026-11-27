'use client';

import Link from 'next/link';
import { useI18n } from '@/lib/i18n';
import { PublicShell } from './Shell';

interface LegalSection {
  h: string;
  p: string[];
}

function Marked({ text }: { text: string }) {
  const marker = '[LEGAL REVIEW NEEDED]';
  if (!text.includes(marker)) return <>{text}</>;
  const [before, after] = text.split(marker);
  return (
    <>
      {before}
      <mark data-testid="legal-marker" className="rounded-sm bg-[#FFE9A8] px-1 font-medium">
        {marker}
      </mark>
      {after}
    </>
  );
}

export function HowItWorks() {
  const { t, list } = useI18n();
  return (
    <PublicShell>
      <div className="page">
        <h1 className="h1">{t('how.title')}</h1>
        <p className="lead">{t('how.lead')}</p>

        <section className="mt-12 rounded bg-night p-6 text-center text-white on-dark">
          <h2 className="text-2xl">{t('how.verdictTitle')}</h2>
          <p className="mx-auto mt-3 max-w-xl text-[#E3E4E6]">{t('how.verdictBody')}</p>
        </section>

        <section className="mt-12">
          <h2 className="h2">{t('how.researchTitle')}</h2>
          <ul className="mx-auto mt-4 max-w-xl list-disc space-y-2 pl-5">
            {list('how.research').map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </section>

        <section className="mt-12">
          <h2 className="h2">{t('how.stepsTitle')}</h2>
          <ol className="mx-auto mt-4 max-w-xl list-decimal space-y-2 pl-5">
            {list('how.steps').map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ol>
        </section>

        <section className="mt-12">
          <h2 className="h2">{t('how.limitsTitle')}</h2>
          <ul className="mx-auto mt-4 max-w-xl list-disc space-y-2 pl-5">
            {list('how.limits').map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </section>

        <section className="mt-12">
          <h2 className="h2">{t('how.randomTitle')}</h2>
          <p className="mx-auto mt-4 max-w-xl">{t('how.randomBody')}</p>
        </section>

        <p className="mx-auto mt-12 max-w-xl text-sm text-muted">
          <Marked text={t('how.legalNote')} />
        </p>
        <p className="mt-6 text-center text-sm">
          <Link href="/privacy" className="inline-flex min-h-touch items-center px-3 text-brand underline underline-offset-4">
            {t('nav.privacy')}
          </Link>
          <Link href="/terms" className="inline-flex min-h-touch items-center px-3 text-brand underline underline-offset-4">
            {t('nav.terms')}
          </Link>
        </p>
      </div>
    </PublicShell>
  );
}

export function LegalPage({ kind }: { kind: 'privacy' | 'terms' }) {
  const { t, list } = useI18n();
  const sections = list<LegalSection>(`${kind}.sections`);
  return (
    <PublicShell>
      <div className="page">
        <h1 className="h1">{t(`${kind}.title`)}</h1>
        <p className="mx-auto mt-4 max-w-xl rounded border-l-4 border-[#8A6A00] bg-[#FFF6D6] px-4 py-3 text-sm text-ink">
          <Marked text={t(`${kind}.legal`)} />
        </p>
        <div className="mx-auto mt-10 max-w-xl space-y-8">
          {sections.map((s, i) => (
            <section key={i}>
              <h2 className="text-xl">{s.h}</h2>
              <div className="mt-2 space-y-3">
                {s.p.map((p, j) => (
                  <p key={j}>
                    <Marked text={p} />
                  </p>
                ))}
              </div>
            </section>
          ))}
        </div>
      </div>
    </PublicShell>
  );
}
