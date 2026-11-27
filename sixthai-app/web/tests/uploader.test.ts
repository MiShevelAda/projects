import { describe, expect, it, vi } from 'vitest';
import { uploadFile } from '@/lib/uploader';

function makeFile(size: number, name = 'call.mp4') {
  const f = new File([new Uint8Array(size)], name);
  return f as File & { name: string };
}

const ok = () => new Response('{}', { status: 200 });

describe('uploadFile', () => {
  it('splits the file into chunks and reports progress', async () => {
    const calls: { url: string; headers: Record<string, string>; size: number }[] = [];
    const fetchImpl = vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, headers: init.headers as Record<string, string>, size: (init.body as Blob).size });
      return ok();
    });
    const progress: number[] = [];
    await uploadFile('abc', makeFile(25), {
      chunkSize: 10,
      retryDelayMs: 0,
      csrf: () => 'tok',
      fetchImpl: fetchImpl as unknown as typeof fetch,
      onProgress: (f) => progress.push(f),
    });
    expect(calls.map((c) => c.url)).toEqual(['/api/calls/abc/chunks/0', '/api/calls/abc/chunks/1', '/api/calls/abc/chunks/2']);
    expect(calls.map((c) => c.size)).toEqual([10, 10, 5]);
    expect(calls[0].headers['X-Total-Chunks']).toBe('3');
    expect(calls[0].headers['X-Filename']).toBe('call.mp4');
    expect(calls[0].headers['X-CSRF-Token']).toBe('tok');
    expect(progress.at(0)).toBe(0);
    expect(progress.at(-1)).toBe(1);
  });

  it('retries a failed chunk and then succeeds', async () => {
    let n = 0;
    const fetchImpl = vi.fn(async () => (++n === 1 ? new Response('{}', { status: 503 }) : ok()));
    await uploadFile('abc', makeFile(5), { chunkSize: 10, retryDelayMs: 0, csrf: () => null, fetchImpl: fetchImpl as unknown as typeof fetch });
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it('gives up after the retry limit', async () => {
    const fetchImpl = vi.fn(async () => new Response('{}', { status: 500 }));
    await expect(
      uploadFile('abc', makeFile(5), { chunkSize: 10, retries: 2, retryDelayMs: 0, csrf: () => null, fetchImpl: fetchImpl as unknown as typeof fetch }),
    ).rejects.toMatchObject({ status: 500 });
    expect(fetchImpl).toHaveBeenCalledTimes(3);
  });

  it('does not retry a client error such as 422', async () => {
    const fetchImpl = vi.fn(async () => new Response('{"detail":"unsupported_type"}', { status: 422 }));
    await expect(
      uploadFile('abc', makeFile(5), { chunkSize: 10, retryDelayMs: 0, csrf: () => null, fetchImpl: fetchImpl as unknown as typeof fetch }),
    ).rejects.toMatchObject({ status: 422, detail: 'unsupported_type' });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it('retries after a network failure', async () => {
    let n = 0;
    const fetchImpl = vi.fn(async () => {
      if (++n === 1) throw new TypeError('Failed to fetch');
      return ok();
    });
    await uploadFile('abc', makeFile(5), { chunkSize: 10, retryDelayMs: 0, csrf: () => null, fetchImpl: fetchImpl as unknown as typeof fetch });
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it('keeps header filenames plain ASCII', async () => {
    const seen: string[] = [];
    const fetchImpl = vi.fn(async (_u: string, init: RequestInit) => {
      seen.push((init.headers as Record<string, string>)['X-Filename']);
      return ok();
    });
    await uploadFile('abc', makeFile(1, 'Gespräch Müller.mp4'), { chunkSize: 10, csrf: () => null, fetchImpl: fetchImpl as unknown as typeof fetch });
    expect(seen[0]).toBe('Gespr_ch M_ller.mp4');
  });
});

describe('uploadFile and a lost session', () => {
  it('tells the app about a 401 and stops', async () => {
    const { onUnauthorized } = await import('@/lib/api');
    const handler = vi.fn();
    onUnauthorized(handler);
    const fetchImpl = vi.fn(async () => new Response('{"detail":"not_authenticated"}', { status: 401 }));
    await expect(
      uploadFile('abc', makeFile(5), { chunkSize: 10, retryDelayMs: 0, csrf: () => null, fetchImpl: fetchImpl as unknown as typeof fetch }),
    ).rejects.toMatchObject({ status: 401 });
    expect(handler).toHaveBeenCalledTimes(1);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    onUnauthorized(null);
  });

  it('does not retry a 413 or 415 and keeps the detail', async () => {
    for (const [status, detail] of [[413, 'quota_exceeded'], [415, 'unsupported_media']] as const) {
      const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ detail }), { status }));
      await expect(
        uploadFile('abc', makeFile(5), { chunkSize: 10, retryDelayMs: 0, csrf: () => null, fetchImpl: fetchImpl as unknown as typeof fetch }),
      ).rejects.toMatchObject({ status, detail });
      expect(fetchImpl).toHaveBeenCalledTimes(1);
    }
  });
});
