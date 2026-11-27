import { describe, expect, it, vi, beforeEach } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import en from '../i18n/en.json';
import de from '../i18n/de.json';
import { dictionaries, translate, useI18n } from '@/lib/i18n';
import { renderWithI18n } from './utils';

const persistLanguage = vi.fn();
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { id: 1, email: 'a@b.co', role: 'user' }, persistLanguage }) }));

import { LanguageToggle } from '@/components/LanguageToggle';

function Probe() {
  const { t } = useI18n();
  return <p>{t('calls.title')}</p>;
}

describe('i18n', () => {
  beforeEach(() => {
    persistLanguage.mockReset();
    persistLanguage.mockResolvedValue(undefined);
    document.cookie = 'lang=; path=/; max-age=0';
  });

  it('both dictionaries have exactly the same keys', () => {
    expect([...dictionaries.de.keys()].sort()).toEqual([...dictionaries.en.keys()].sort());
  });

  it('has no em-dashes and no hype words in copy', () => {
    const all = JSON.stringify(en) + JSON.stringify(de);
    expect(all).not.toMatch(/—|–/);
    expect(all).not.toMatch(/revolutionary|unlock|seamless|lie detect(or|ion) works|liar\b/i);
  });

  it('keeps the legal placeholder marker on privacy, terms and how-it-works', () => {
    for (const l of ['en', 'de'] as const) {
      expect(translate(l, 'privacy.legal')).toContain('[LEGAL REVIEW NEEDED]');
      expect(translate(l, 'terms.legal')).toContain('[LEGAL REVIEW NEEDED]');
      expect(translate(l, 'how.legalNote')).toContain('[LEGAL REVIEW NEEDED]');
    }
  });

  it('switches the language, sets the cookie and saves it to the account', async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <>
        <LanguageToggle />
        <Probe />
      </>,
    );
    expect(screen.getByText('Your calls')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'de' }));
    expect(screen.getByText('Deine Gespräche')).toBeInTheDocument();
    expect(document.cookie).toContain('lang=de');
    expect(persistLanguage).toHaveBeenCalledWith('de');
    expect(screen.getByRole('button', { name: 'de' })).toHaveAttribute('aria-pressed', 'true');
  });
});
