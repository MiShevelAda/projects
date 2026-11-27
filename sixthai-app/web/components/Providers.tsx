'use client';

import type { ReactNode } from 'react';
import { AuthProvider } from '@/lib/auth';
import { I18nProvider, type Lang } from '@/lib/i18n';

export function Providers({ lang, children }: { lang: Lang; children: ReactNode }) {
  return (
    <I18nProvider initial={lang}>
      <AuthProvider>{children}</AuthProvider>
    </I18nProvider>
  );
}
