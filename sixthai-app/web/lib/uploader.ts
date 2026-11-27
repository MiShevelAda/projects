import { readCookie, ApiError, notifyUnauthorized } from './api';

export const CHUNK_SIZE = 8 * 1024 * 1024;
export const ALLOWED_EXTENSIONS = ['mp4', 'mov', 'webm', 'mkv', 'm4a', 'mp3', 'wav'];

export interface UploadOptions {
  chunkSize?: number;
  retries?: number;
  /** Base delay between retries in ms. Set 0 in tests. */
  retryDelayMs?: number;
  onProgress?: (fraction: number, sentChunks: number, totalChunks: number) => void;
  signal?: AbortSignal;
  fetchImpl?: typeof fetch;
  csrf?: () => string | null;
}

export function extensionOf(name: string): string {
  const i = name.lastIndexOf('.');
  return i < 0 ? '' : name.slice(i + 1).toLowerCase();
}

export function isAllowedFile(name: string): boolean {
  return ALLOWED_EXTENSIONS.includes(extensionOf(name));
}

/** Header values must be plain ASCII. The server only uses the extension. */
export function safeFilename(name: string): string {
  return name.replace(/[^\w.\- ]/g, '_').slice(0, 200) || 'upload';
}

function sleep(ms: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('Aborted', 'AbortError'));
    const t = setTimeout(resolve, ms);
    signal?.addEventListener(
      'abort',
      () => {
        clearTimeout(t);
        reject(new DOMException('Aborted', 'AbortError'));
      },
      { once: true },
    );
  });
}

/**
 * Sends the file in chunks, one at a time, chunk numbers starting at 0.
 * Each chunk is retried with backoff. A failed upload is resumed by calling this again:
 * the contract has no "which chunks exist" route, so every chunk is simply sent again.
 */
export async function uploadFile(callId: string, file: Blob & { name: string }, opts: UploadOptions = {}) {
  const chunkSize = opts.chunkSize ?? CHUNK_SIZE;
  const retries = opts.retries ?? 3;
  const delay = opts.retryDelayMs ?? 800;
  const doFetch = opts.fetchImpl ?? fetch.bind(globalThis);
  const csrf = opts.csrf ?? (() => readCookie('csrf'));
  const total = Math.max(1, Math.ceil(file.size / chunkSize));
  const filename = safeFilename(file.name);

  opts.onProgress?.(0, 0, total);
  for (let n = 0; n < total; n++) {
    const blob = file.slice(n * chunkSize, Math.min(file.size, (n + 1) * chunkSize));
    let attempt = 0;
    for (;;) {
      if (opts.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      try {
        const headers: Record<string, string> = {
          'Content-Type': 'application/octet-stream',
          'X-Total-Chunks': String(total),
          'X-Filename': filename,
        };
        const token = csrf();
        if (token) headers['X-CSRF-Token'] = token;
        const res = await doFetch(`/api/calls/${callId}/chunks/${n}`, {
          method: 'PUT',
          headers,
          body: blob,
          credentials: 'same-origin',
          signal: opts.signal,
        });
        if (!res.ok) {
          let detail = '';
          try {
            detail = (await res.json())?.detail ?? '';
          } catch {
            /* not JSON */
          }
          const err = new ApiError(res.status, String(detail));
          if (res.status === 401) notifyUnauthorized(String(detail));
          // Client errors other than rate limits will not get better by retrying.
          if (res.status >= 400 && res.status < 500 && res.status !== 429 && res.status !== 408) {
            (err as ApiError & { fatal?: boolean }).fatal = true;
          }
          throw err;
        }
        break;
      } catch (e) {
        if (e instanceof DOMException && e.name === 'AbortError') throw e;
        const fatal = (e as { fatal?: boolean }).fatal;
        attempt++;
        if (fatal || attempt > retries) throw e instanceof ApiError ? e : new ApiError(0, 'network');
        await sleep(delay * 2 ** (attempt - 1), opts.signal);
      }
    }
    opts.onProgress?.((n + 1) / total, n + 1, total);
  }
}
