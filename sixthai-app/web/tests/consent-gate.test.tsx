import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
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

const COPY = [
  'Everyone on this call knew it was recorded and agreed to AI analysis of voice and facial movement.',
  'This is a call with an outside party (client, investor, partner, supplier). It is not a call with my own employees or colleagues, and not a job interview.',
  'I accept the beta terms.',
];

describe('consent gate', () => {
  it('shows the exact consent copy', () => {
    renderWithI18n(<UploadForm />);
    for (const c of COPY) expect(screen.getByLabelText(new RegExp(c.slice(0, 40).replace(/[()]/g, '.')))).toBeInTheDocument();
  });

  it('keeps the button disabled until a file and all three boxes are set', async () => {
    const user = userEvent.setup();
    renderWithI18n(<UploadForm />);
    const button = screen.getByRole('button', { name: 'Upload and analyse' });
    expect(button).toBeDisabled();

    const file = new File(['abc'], 'call.mp4', { type: 'video/mp4' });
    await user.upload(screen.getByTestId('file-input'), file);
    expect(button).toBeDisabled();

    const boxes = screen.getAllByRole('checkbox');
    expect(boxes).toHaveLength(3);
    await user.click(boxes[0]);
    await user.click(boxes[1]);
    expect(button).toBeDisabled();
    await user.click(boxes[2]);
    expect(button).toBeEnabled();

    await user.click(boxes[1]);
    expect(button).toBeDisabled();
  });

  it('rejects an unsupported file type', async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderWithI18n(<UploadForm />);
    await user.upload(screen.getByTestId('file-input'), new File(['x'], 'notes.txt', { type: 'text/plain' }));
    expect(screen.getByRole('alert')).toHaveTextContent('not supported');
  });

  it('sends all three flags true when creating the call', async () => {
    const user = userEvent.setup();
    createCall.mockResolvedValue({ id: 'c1', status: 'created' });
    processCall.mockResolvedValue(undefined);
    uploadFile.mockResolvedValue(undefined);
    renderWithI18n(<UploadForm />);
    await user.upload(screen.getByTestId('file-input'), new File(['abc'], 'call.mp4', { type: 'video/mp4' }));
    for (const b of screen.getAllByRole('checkbox')) await user.click(b);
    await user.click(screen.getByRole('button', { name: 'Upload and analyse' }));
    expect(createCall).toHaveBeenCalledWith('call', 'auto', { informed: true, external_party: true, terms: true });
    expect(uploadFile).toHaveBeenCalled();
    expect(processCall).toHaveBeenCalledWith('c1');
  });
});
