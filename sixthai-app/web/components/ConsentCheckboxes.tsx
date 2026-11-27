'use client';

import Link from 'next/link';
import { useI18n } from '@/lib/i18n';
import type { Consent } from '@/lib/types';

const ITEMS: { key: keyof Consent; copy: string }[] = [
  { key: 'informed', copy: 'upload.consentInformed' },
  { key: 'external_party', copy: 'upload.consentExternal' },
  { key: 'terms', copy: 'upload.consentTerms' },
];

export function allConsented(c: Consent): boolean {
  return c.informed && c.external_party && c.terms;
}

export function ConsentCheckboxes({
  value,
  onChange,
  disabled,
}: {
  value: Consent;
  onChange: (c: Consent) => void;
  disabled?: boolean;
}) {
  const { t } = useI18n();
  return (
    <fieldset className="rounded border border-line p-4 sm:p-5" disabled={disabled}>
      <legend className="px-2 text-sm font-medium">{t('upload.consentTitle')}</legend>
      <div className="space-y-1">
        {ITEMS.map(({ key, copy }) => (
          <label key={key} className="flex min-h-touch cursor-pointer items-start gap-3 py-2">
            <input
              type="checkbox"
              name={key}
              checked={value[key]}
              onChange={(e) => onChange({ ...value, [key]: e.target.checked })}
              className="mt-0.5 h-6 w-6 shrink-0 cursor-pointer accent-brand"
            />
            <span className="text-[15px] leading-snug">
              {t(copy)}
              {key === 'terms' && (
                <>
                  {' '}
                  <Link href="/terms" target="_blank" className="text-brand underline underline-offset-4">
                    {t('upload.termsLink')}
                  </Link>
                </>
              )}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
