import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ApiError } from '@/lib/api';
import { renderWithI18n } from './utils';

const replace = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  useParams: () => ({ id: 'c1' }),
  usePathname: () => '/calls/c1',
}));
vi.mock('@/components/Shell', () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
const getCall = vi.fn();
const deleteCall = vi.fn();
vi.mock('@/lib/api', async (orig) => {
  const mod = await orig<typeof import('@/lib/api')>();
  return {
    ...mod,
    api: { ...mod.api, getCall: (...a: unknown[]) => getCall(...a), deleteCall: (...a: unknown[]) => deleteCall(...a) },
  };
});

import { CallView } from '@/components/CallView';

const failedCall = { id: 'c1', title: 'Old call', status: 'failed', step: null, progress: 0, eta_s: null, error: null, source_type: 'audio', duration_s: null, language: 'en', counterpart: null };

async function openConfirm(user: ReturnType<typeof userEvent.setup>) {
  renderWithI18n(<CallView />);
  await user.click(await screen.findByRole('button', { name: 'Delete this call' }));
  return screen.getByRole('alertdialog');
}

afterEach(() => {
  vi.useRealTimers();
  getCall.mockReset();
  deleteCall.mockReset();
  replace.mockReset();
});

describe('delete a call', () => {
  it('shows a progress state and keeps the button disabled until the response', async () => {
    getCall.mockResolvedValue(failedCall);
    let finish!: () => void;
    deleteCall.mockReturnValue(new Promise<void>((r) => (finish = r)));
    const user = userEvent.setup();
    await openConfirm(user);
    await user.click(screen.getByRole('button', { name: 'Delete for good' }));
    const busy = await screen.findByRole('button', { name: 'Deleting' });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
    expect(screen.getByText(/up to 15 seconds/)).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
    await act(async () => finish());
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/'));
  });

  it('shows a clear message when the request times out and lets the user try again', async () => {
    getCall.mockResolvedValue(failedCall);
    // Never answers by itself, ends when the client aborts it.
    deleteCall.mockImplementation(
      (_id: string, signal: AbortSignal) =>
        new Promise((_res, rej) => signal.addEventListener('abort', () => rej(new DOMException('Aborted', 'AbortError')))),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await openConfirm(user);
    await user.click(screen.getByRole('button', { name: 'Delete for good' }));
    expect(await screen.findByRole('button', { name: 'Deleting' })).toBeDisabled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('took longer than expected');
    expect(screen.getByRole('button', { name: 'Delete for good' })).toBeEnabled();
    expect(replace).not.toHaveBeenCalled();
  });

  it('treats a 404 after a retry as done', async () => {
    getCall.mockResolvedValue(failedCall);
    deleteCall.mockRejectedValue(new ApiError(404, 'not_found'));
    const user = userEvent.setup();
    await openConfirm(user);
    await user.click(screen.getByRole('button', { name: 'Delete for good' }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/'));
  });

  it('keeps the dialog open with a message on another failure', async () => {
    getCall.mockResolvedValue(failedCall);
    deleteCall.mockRejectedValue(new ApiError(500, 'server_error'));
    const user = userEvent.setup();
    await openConfirm(user);
    await user.click(screen.getByRole('button', { name: 'Delete for good' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('could not delete this call');
    expect(screen.getByRole('button', { name: 'Delete for good' })).toBeEnabled();
  });
});
