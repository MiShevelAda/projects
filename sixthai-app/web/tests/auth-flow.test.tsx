import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ApiError, onUnauthorized, request } from '@/lib/api';
import en from '../i18n/en.json';
import de from '../i18n/de.json';
import { renderWithI18n } from './utils';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => '/login' }));
vi.mock('@/components/Shell', () => ({
  PublicShell: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  AppShell: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
const signup = vi.fn();
const login = vi.fn();
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: null, signup, login }) }));
const changePassword = vi.fn();
vi.mock('@/lib/api', async (orig) => {
  const mod = await orig<typeof import('@/lib/api')>();
  return { ...mod, api: { ...mod.api, changePassword: (...a: unknown[]) => changePassword(...a) } };
});

import { AuthForm } from '@/components/AuthForm';
import { ChangePasswordForm } from '@/components/ChangePasswordForm';

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  onUnauthorized(null);
  signup.mockReset();
  login.mockReset();
  changePassword.mockReset();
  window.history.replaceState({}, '', '/');
});

describe('signup errors', () => {
  async function fillAndSubmit(user: ReturnType<typeof userEvent.setup>) {
    await user.type(screen.getByLabelText('Email'), 'a@example.com');
    await user.type(screen.getByLabelText('Password'), 'a-long-password-1');
    await user.type(screen.getByLabelText('Invite code'), 'BETA-DEMO');
    await user.click(screen.getByRole('button', { name: 'Create account' }));
  }

  it('shows one neutral message for a generic 400 signup_failed', async () => {
    signup.mockRejectedValue(new ApiError(400, 'signup_failed'));
    const user = userEvent.setup();
    renderWithI18n(<AuthForm mode="signup" />);
    await fillAndSubmit(user);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('We could not create that account. Check the invite code and try again.');
    expect(alert.textContent).not.toMatch(/already|exists|taken/i);
  });

  it('keeps the invite message for invite_invalid', async () => {
    signup.mockRejectedValue(new ApiError(400, 'invite_invalid'));
    const user = userEvent.setup();
    renderWithI18n(<AuthForm mode="signup" />);
    await fillAndSubmit(user);
    expect(await screen.findByRole('alert')).toHaveTextContent('invite code is not valid');
  });

  it('has a German neutral message and no email-exists copy in either language', () => {
    expect(de.auth.errors.signup_failed).toContain('Einladungscode');
    for (const d of [en, de]) expect(Object.keys(d.auth.errors)).not.toContain('email_taken');
  });
});

describe('401 handling', () => {
  it('calls the unauthorized handler on a 401 from any request', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(401, { detail: 'not_authenticated' })));
    const handler = vi.fn();
    onUnauthorized(handler);
    await expect(request('GET', '/calls')).rejects.toMatchObject({ status: 401 });
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it('does not treat a wrong password (invalid_credentials) as a lost session', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(401, { detail: 'invalid_credentials' })));
    const handler = vi.fn();
    onUnauthorized(handler);
    await expect(request('POST', '/auth/password', { body: {}, headers: {} })).rejects.toMatchObject({ status: 401 });
    expect(handler).not.toHaveBeenCalled();
  });

  it('the login page shows "Please sign in again." when sent there after a 401', async () => {
    window.history.replaceState({}, '', '/login?next=%2F&expired=1');
    renderWithI18n(<AuthForm mode="login" />);
    expect(await screen.findByRole('status')).toHaveTextContent('Please sign in again.');
  });

  it('shows no such message on a plain visit', () => {
    renderWithI18n(<AuthForm mode="login" />);
    expect(screen.queryByText('Please sign in again.')).toBeNull();
    expect(de.auth.sessionExpired).toBe('Bitte melde dich erneut an.');
  });
});

describe('change password form', () => {
  it('rejects a short new password before sending', async () => {
    const user = userEvent.setup();
    renderWithI18n(<ChangePasswordForm />);
    await user.type(screen.getByLabelText('Current password'), 'old-password-1');
    await user.type(screen.getByLabelText('New password'), 'short');
    await user.click(screen.getByRole('button', { name: 'Change password' }));
    expect(screen.getByRole('alert')).toHaveTextContent('at least 10 characters');
    expect(changePassword).not.toHaveBeenCalled();
  });

  it('sends both passwords, shows success and clears the fields', async () => {
    changePassword.mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderWithI18n(<ChangePasswordForm />);
    await user.type(screen.getByLabelText('Current password'), 'old-password-1');
    await user.type(screen.getByLabelText('New password'), 'new-password-22');
    await user.click(screen.getByRole('button', { name: 'Change password' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Your password was changed.'));
    expect(changePassword).toHaveBeenCalledWith('old-password-1', 'new-password-22');
    expect(screen.getByLabelText('New password')).toHaveValue('');
  });

  it('shows the wrong-password message on 401 invalid_credentials', async () => {
    changePassword.mockRejectedValue(new ApiError(401, 'invalid_credentials'));
    const user = userEvent.setup();
    renderWithI18n(<ChangePasswordForm />);
    await user.type(screen.getByLabelText('Current password'), 'wrong-password');
    await user.type(screen.getByLabelText('New password'), 'new-password-22');
    await user.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Your current password is wrong.');
  });

  it('is available in German', async () => {
    renderWithI18n(<ChangePasswordForm />, 'de');
    expect(screen.getByLabelText('Aktuelles Passwort')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Passwort ändern' })).toBeInTheDocument();
  });
});
