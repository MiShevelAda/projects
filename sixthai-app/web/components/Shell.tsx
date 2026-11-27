'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, type ReactNode } from 'react';
import { useAuth } from '@/lib/auth';
import { useI18n } from '@/lib/i18n';
import { LanguageToggle } from './LanguageToggle';
import { Skeleton } from './ui';
import { Wordmark } from './Wordmark';

function Footer() {
  const { t } = useI18n();
  return (
    <footer className="on-dark mt-auto bg-night px-4 py-10 text-white">
      <div className="mx-auto flex max-w-5xl flex-col items-center gap-4 text-center">
        <Wordmark tone="dark" />
        <p className="text-sm text-[#C9CBCF]">
          {t('footer.tagline')} {t('footer.beta')}
        </p>
        <nav aria-label="Footer" className="flex flex-wrap justify-center gap-x-2">
          {[
            ['/how-it-works', 'nav.howItWorks'],
            ['/privacy', 'nav.privacy'],
            ['/terms', 'nav.terms'],
          ].map(([href, key]) => (
            <Link key={href} href={href} className="inline-flex min-h-touch items-center px-3 text-sm underline-offset-4 hover:underline">
              {t(key)}
            </Link>
          ))}
        </nav>
      </div>
    </footer>
  );
}

function Frame({ children, nav, right }: { children: ReactNode; nav?: ReactNode; right: ReactNode }) {
  const { t } = useI18n();
  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-4 focus:py-3 focus:text-ink focus:shadow"
      >
        {t('common.skipToContent')}
      </a>
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-4 px-4 py-2">
          <Link href="/" className="inline-flex min-h-touch items-center" aria-label="SixthAI">
            <Wordmark />
          </Link>
          <div className="order-2 sm:order-3">{right}</div>
          {nav && <div className="order-3 w-full sm:order-2 sm:w-auto">{nav}</div>}
        </div>
      </header>
      <main id="main" className="flex-1">
        {children}
      </main>
      <Footer />
    </div>
  );
}

/** Pages anyone can open: login, signup, legal. */
export function PublicShell({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const { t } = useI18n();
  return (
    <Frame
      right={
        <div className="flex items-center gap-1">
          <Link href={user ? '/' : '/login'} className="inline-flex min-h-touch items-center px-3 text-sm font-medium hover:bg-mist">
            {user ? t('nav.calls') : t('nav.login')}
          </Link>
          <LanguageToggle />
        </div>
      }
    >
      {children}
    </Frame>
  );
}

/** Pages that need a session. Sends visitors to /login. */
export function AppShell({ children, adminOnly = false }: { children: ReactNode; adminOnly?: boolean }) {
  const { user, loading, logout, sessionExpired } = useAuth();
  const { t } = useI18n();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (!loading && !user) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}${sessionExpired ? '&expired=1' : ''}`);
    }
  }, [loading, user, router, pathname, sessionExpired]);

  const links: [string, string][] = [
    ['/', 'nav.calls'],
    ['/upload', 'nav.upload'],
    ['/settings', 'nav.settings'],
  ];
  if (user?.role === 'admin') links.push(['/admin', 'nav.admin']);

  return (
    <Frame
      nav={
        <nav aria-label={t('nav.main')} className="flex flex-wrap items-center gap-x-1">
          {links.map(([href, key]) => {
            const active = href === '/' ? pathname === '/' : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? 'page' : undefined}
                className={`inline-flex min-h-touch items-center px-3 text-sm font-medium hover:bg-mist ${
                  active ? 'underline decoration-2 underline-offset-8' : ''
                }`}
              >
                {t(key)}
              </Link>
            );
          })}
          <button type="button" className="inline-flex min-h-touch items-center px-3 text-sm font-medium hover:bg-mist" onClick={() => logout().then(() => router.replace('/login'))}>
            {t('nav.logout')}
          </button>
        </nav>
      }
      right={<LanguageToggle />}
    >
      {loading || !user ? (
        <div className="page" aria-busy="true">
          <Skeleton className="mx-auto h-9 w-64" />
          <Skeleton className="mt-8 h-32 w-full" />
        </div>
      ) : adminOnly && user.role !== 'admin' ? (
        <div className="page">
          <p className="text-center text-muted">{t('admin.forbidden')}</p>
        </div>
      ) : (
        children
      )}
    </Frame>
  );
}
