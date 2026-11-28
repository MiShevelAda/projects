import { describe, expect, it, vi, beforeEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import en from '../i18n/en.json';
import de from '../i18n/de.json';
import { ApiError } from '@/lib/api';
import { renderWithI18n } from './utils';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => '/upload' }));
vi.mock('@/components/Shell', () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
const createCall = vi.fn();
const processCall = vi.fn();
vi.mock('@/lib/api', async (orig) => {
  const mod = await orig<typeof import('@/lib/api')>();
  return { ...mod, api: { ...mod.api, createCall: (...a: unknown[]) => createCall(...a), process: (...a: unknown[]) => processCall(...a) } };
});
const uploadFile = vi.fn();
vi.mock('@/lib/uploader', async (orig) => {
  const mod = await orig<typeof import('@/lib/uploader')>();
  return { ...mod, uploadFile: (...a: unknown[]) => uploadFile(...a) };
});

import { UploadForm } from '@/components/UploadForm';

async function submitWith(user: ReturnType<typeof userEvent.setup>) {
  await user.upload(screen.getByTestId('file-input'), new File(['abc'], 'call.mp4', { type: 'video/mp4' }));
  for (const b of screen.getAllByRole('checkbox')) await user.click(b);
  await user.click(screen.getByRole('button', { name: 'Upload and analyse' }));
}

const CASES: [string, () => void, string][] = [
  ['413 quota_exceeded', () => uploadFile.mockRejectedValue(new ApiError(413, 'quota_exceeded')), en.upload.errors.quota_exceeded],
  ['413 media_too_long', () => uploadFile.mockRejectedValue(new ApiError(413, 'media_too_long')), en.upload.errors.media_too_long],
  ['413 resolution_too_large', () => uploadFile.mockRejectedValue(new ApiError(413, 'resolution_too_large')), en.upload.errors.resolution_too_large],
  ['413 upload_too_large', () => uploadFile.mockRejectedValue(new ApiError(413, 'upload_too_large')), en.upload.errors.too_large],
  ['415 no_audio', () => uploadFile.mockRejectedValue(new ApiError(415, 'no_audio')), en.upload.errors.no_audio],
  ['415 unsupported_media', () => uploadFile.mockRejectedValue(new ApiError(415, 'unsupported_media')), en.upload.errors.not_media],
  ['429 too_many_jobs on process', () => processCall.mockRejectedValue(new ApiError(429, 'too_many_jobs')), en.upload.errors.too_many_jobs],
  ['429 daily_limit', () => createCall.mockRejectedValue(new ApiError(429, 'daily_limit')), en.upload.errors.daily_limit],
];

describe('upload error messages', () => {
  beforeEach(() => {
    createCall.mockReset().mockResolvedValue({ id: 'c1', status: 'created' });
    processCall.mockReset().mockResolvedValue(undefined);
    uploadFile.mockReset().mockResolvedValue(undefined);
  });

  it.each(CASES)('%s has its own message', async (_name, arrange, expected) => {
    arrange();
    const user = userEvent.setup();
    renderWithI18n(<UploadForm />);
    await submitWith(user);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(expected);
    if (expected !== en.upload.errors.too_large) expect(alert).not.toHaveTextContent('2 GB');
  });

  it('shows the German message for the new codes', async () => {
    uploadFile.mockRejectedValue(new ApiError(413, 'media_too_long'));
    const user = userEvent.setup();
    renderWithI18n(<UploadForm />, 'de');
    await user.upload(screen.getByTestId('file-input'), new File(['abc'], 'call.mp4', { type: 'video/mp4' }));
    for (const b of screen.getAllByRole('checkbox')) await user.click(b);
    await user.click(screen.getByRole('button', { name: /Hochladen/ }));
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(de.upload.errors.media_too_long));
  });

  it('the new messages are distinct and the minute hint is on 415 and too_many_jobs', () => {
    for (const d of [en, de]) {
      const e = d.upload.errors;
      const msgs = [e.too_large, e.quota_exceeded, e.media_too_long, e.resolution_too_large, e.not_media, e.no_audio, e.too_many_jobs];
      expect(new Set(msgs).size).toBe(msgs.length);
      expect(e.not_media).toMatch(/minute/i);
      expect(e.too_many_jobs).toMatch(/minute/i);
    }
  });
});
