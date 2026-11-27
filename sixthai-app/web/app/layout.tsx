import type { Metadata, Viewport } from 'next';
import { cookies } from 'next/headers';
import type { ReactNode } from 'react';
import { Providers } from '@/components/Providers';
import { isLang, translate } from '@/lib/i18n-core';
import './globals.css';

export const viewport: Viewport = { width: 'device-width', initialScale: 1 };

export async function generateMetadata(): Promise<Metadata> {
  const c = await cookies();
  const raw = c.get('lang')?.value;
  const lang = isLang(raw) ? raw : 'en';
  return {
    title: translate(lang, 'meta.title'),
    description: translate(lang, 'meta.description'),
    robots: { index: false, follow: false },
  };
}

export default async function RootLayout({ children }: { children: ReactNode }) {
  const c = await cookies();
  const raw = c.get('lang')?.value;
  const lang = isLang(raw) ? raw : 'en';
  return (
    <html lang={lang}>
      <body>
        <Providers lang={lang}>{children}</Providers>
      </body>
    </html>
  );
}
