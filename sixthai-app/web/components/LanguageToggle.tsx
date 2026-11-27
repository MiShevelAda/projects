'use client';

import { useAuth } from '@/lib/auth';
import { LANGS, useI18n, type Lang } from '@/lib/i18n';

export function LanguageToggle({ tone = 'light' }: { tone?: 'light' | 'dark' }) {
  const { lang, setLang, t } = useI18n();
  const { user, persistLanguage } = useAuth();
  const base = tone === 'dark' ? 'text-white hover:bg-white/10' : 'text-ink hover:bg-mist';
  const on = tone === 'dark' ? 'bg-white text-night' : 'bg-night text-white';
  async function choose(l: Lang) {
    if (l === lang) return;
    setLang(l);
    if (user) await persistLanguage(l).catch(() => undefined);
  }
  return (
    <div role="group" aria-label={t('common.switchLanguage')} className="inline-flex gap-1">
      {LANGS.map((l) => (
        <button
          key={l}
          type="button"
          lang={l}
          aria-pressed={lang === l}
          onClick={() => choose(l)}
          className={`min-h-touch min-w-touch rounded px-2 text-sm font-medium uppercase tracking-wide ${
            lang === l ? on : base
          }`}
        >
          {l}
        </button>
      ))}
    </div>
  );
}
