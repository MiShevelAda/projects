// Web app against the REAL api and engine (demo mode, tiny.en Whisper). See playwright.real.config.ts.
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const FIX = process.env.E2E_FIXTURES ?? '/tmp/sixthai-fixtures';
const DATA_DIR = process.env.E2E_DATA_DIR ?? '/tmp/sixthai-e2e-data';
const REPORT = '/tmp/sixthai-e2e-report.jsonl';
const ADMIN = { email: 'admin@example.com', password: 'admin-password-1' };

function note(o: Record<string, unknown>) {
  fs.appendFileSync(REPORT, JSON.stringify(o) + '\n');
}

function filesMentioning(dir: string, needle: string): string[] {
  const hits: string[] = [];
  const walk = (d: string) => {
    if (!fs.existsSync(d)) return;
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (p.includes(needle)) hits.push(p);
      if (e.isDirectory()) walk(p);
    }
  };
  walk(dir);
  return hits;
}

async function csrf(req: APIRequestContext): Promise<string> {
  const r = await req.get('/api/auth/csrf');
  return (await r.json()).csrf;
}

async function makeInvite(req: APIRequestContext): Promise<string> {
  let token = await csrf(req);
  const login = await req.post('/api/auth/login', { data: ADMIN, headers: { 'X-CSRF-Token': token } });
  expect(login.status()).toBe(200);
  token = await csrf(req);
  const inv = await req.post('/api/admin/invites', { data: { max_uses: 5, expires_days: 7 }, headers: { 'X-CSRF-Token': token } });
  expect(inv.status()).toBe(200);
  return (await inv.json()).code as string;
}

function watchConsole(page: Page, label: string, bag: string[]) {
  page.on('console', (m) => {
    if (m.type() === 'error' || m.type() === 'warning') bag.push(`[${label}] console.${m.type()}: ${m.text()} @ ${m.location().url}`);
  });
  page.on('pageerror', (e) => bag.push(`[${label}] pageerror: ${e.message}`));
  page.on('response', (r) => {
    if (r.status() >= 400) bag.push(`[${label}] ${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
  });
}

async function signupAndCall(page: Page, invite: string, file: string, title: string) {
  const email = `real-${Date.now()}-${Math.floor(Math.random() * 1e4)}@example.com`;
  await page.goto('/signup');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('a-long-password-1');
  await page.getByLabel('Invite code').fill(invite);
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
  await page.getByRole('link', { name: 'Upload your first call' }).click();
  await page.getByTestId('file-input').setInputFiles(file);
  await page.getByLabel('Call title').fill(title);
  const boxes = page.getByRole('checkbox');
  for (let i = 0; i < 3; i++) await boxes.nth(i).check();
  await page.getByRole('button', { name: 'Upload and analyse' }).click();
  await expect(page).toHaveURL(/\/calls\/[\w-]+$/);
  return page.url().split('/').pop()!;
}

async function pickCounterpart(page: Page) {
  await expect(page.getByRole('heading', { name: 'Who is the outside party?' })).toBeVisible({ timeout: 240_000 });
  const radios = page.getByRole('radio');
  expect(await radios.count()).toBeGreaterThanOrEqual(2);
  note({ event: 'speakers_shown', quotes: undefined, radios: await radios.count() });
  await radios.nth(1).check();
  await page.getByRole('button', { name: 'This is the counterpart' }).click();
}

test.describe.configure({ mode: 'serial' });
let invite = '';
const consoleBag: string[] = [];

test.beforeAll(async ({ playwright }) => {
  fs.writeFileSync(REPORT, '');
  const req = await playwright.request.newContext({ baseURL: 'http://127.0.0.1:3020' });
  invite = await makeInvite(req);
  await req.dispose();
});

test.afterAll(() => {
  fs.writeFileSync('/tmp/sixthai-e2e-console.txt', consoleBag.join('\n') + '\n');
});

test('short call: zero moments shows a sensible empty state', async ({ page }) => {
  watchConsole(page, 'short', consoleBag);
  const id = await signupAndCall(page, invite, path.join(FIX, 'short_dialogue.wav'), 'Short call');
  await pickCounterpart(page);
  // Done: either an empty state or (if the engine finds something) cards. We want zero here.
  await expect(page.getByText('Signals, not verdicts', { exact: true })).toBeVisible({ timeout: 240_000 });
  await expect(page.getByText('No moments to check were found in this call.')).toBeVisible();
  await expect(page.getByTestId('moment-card')).toHaveCount(0);
  await expect(page.getByText('Application error')).toHaveCount(0);
  // The api says revealed straight away, so the summary is visible.
  const deb = await (await page.request.get(`/api/calls/${id}/debrief`)).json();
  note({ event: 'short_debrief', revealed: deb.revealed, moments: deb.moments.length, summary: deb.summary });
  expect(deb.revealed).toBe(true);
  expect(deb.summary).not.toMatch(/\[\d+:\d\d\]/);
  // Delete
  await page.getByRole('button', { name: 'Delete this call' }).click();
  await page.getByRole('button', { name: 'Delete for good' }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
  expect(filesMentioning(DATA_DIR, id)).toEqual([]);
});

test('long call: full flow with moments, rating, reveal, German, delete', async ({ page }) => {
  watchConsole(page, 'long', consoleBag);
  const id = await signupAndCall(page, invite, path.join(FIX, 'long_dialogue_44k.wav'), 'Long call');
  const t0 = Date.now();

  // Phase 1 to the picker; the raw upload must exist on disk meanwhile.
  await expect(page.getByRole('heading', { name: 'Who is the outside party?' })).toBeVisible({ timeout: 240_000 });
  const t1 = Date.now();
  const during = filesMentioning(DATA_DIR, id);
  note({ event: 'files_during_processing', during });
  expect(during.length).toBeGreaterThan(0);
  const quotes = await page.getByRole('radio').count();
  expect(quotes).toBeGreaterThanOrEqual(2);
  await page.getByRole('radio').nth(1).check();
  await page.getByRole('button', { name: 'This is the counterpart' }).click();

  // Phase 2 to done. Eval mode: plain cards.
  await expect(page.getByText('Rate every moment. Then we show what the analysis saw.')).toBeVisible({ timeout: 400_000 });
  const t2 = Date.now();
  note({ event: 'timing_s', phase1: (t1 - t0) / 1000, phase2: (t2 - t1) / 1000, total: (t2 - t0) / 1000 });
  const cards = page.getByTestId('moment-card');
  const n = await cards.count();
  expect(n).toBeGreaterThan(0);
  note({ event: 'moment_count', n });

  // Leak check on raw API responses before reveal.
  const deb = await (await page.request.get(`/api/calls/${id}/debrief`)).text();
  const tl = await (await page.request.get(`/api/calls/${id}/timeline`)).text();
  const tr = await (await page.request.get(`/api/calls/${id}/transcript`)).text();
  const leaks: string[] = [];
  for (const key of ['"kind"', '"cues"', '"channels"', '"confidence"', '"said"', '"showed"']) {
    if (deb.includes(key)) leaks.push(`debrief has ${key}`);
    if (tl.includes(key)) leaks.push(`timeline has ${key}`);
  }
  const trj = JSON.parse(tr) as { moment_id: string | null }[];
  if (trj.some((u) => u.moment_id)) leaks.push('transcript has moment_id before reveal');
  note({ event: 'leak_check', leaks, debrief_prefix: deb.slice(0, 300) });
  expect(leaks).toEqual([]);
  await expect(page.getByText('Confidence')).toHaveCount(0);
  await expect(page.getByText('Point to check')).toHaveCount(0);

  const labels = ['Yes', 'No', 'Unsure'];
  for (let i = 0; i < n; i++) {
    await cards.nth(i).getByRole('button', { name: labels[i % 3], exact: true }).click();
    if (i < n - 1) await expect(page.getByText(`${i + 1} of ${n} rated`)).toBeVisible();
  }
  await expect(page.getByText('Done. Here is what the analysis saw.')).toBeVisible();
  await expect(page.getByText('Random moment, for comparison')).toHaveCount(Math.floor(n / 2));
  await expect(page.getByText('Confidence:').first()).toBeVisible();
  await expect(page.getByText('They said').first()).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Timeline' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Top line' })).toBeVisible();
  const revealed = await (await page.request.get(`/api/calls/${id}/debrief`)).json();
  expect(revealed.summary).not.toMatch(/\[\d+:\d\d\]/);
  expect(revealed.point_to_check?.text ?? '').not.toMatch(/\[\d+:\d\d\]/);
  note({ event: 'revealed', revealed: revealed.revealed, cues: revealed.moments.filter((m: { cues?: string[] }) => m.cues).map((m: { cues: string[] }) => m.cues) });

  // After reveal the rating is final: controls are locked and the api answers 409 already_revealed.
  await expect(page.getByTestId('rating-locked')).toHaveCount(n);
  await expect(page.getByTestId('moment-card').first().getByRole('button', { name: 'Yes', exact: true })).toBeDisabled();
  // page.request, not fetch in the page: a 409 in the page would add a line to the console check below.
  const csrf = (await page.context().cookies()).find((c) => c.name === 'csrf')?.value ?? '';
  const r409 = await page.request.post('/api/feedback', {
    headers: { 'X-CSRF-Token': csrf },
    data: { moment_id: revealed.moments[0].id, rating: 'no' },
  });
  const again = { status: r409.status(), detail: (await r409.json()).detail };
  expect(again).toEqual({ status: 409, detail: 'already_revealed' });

  // Raw upload is gone after processing (DELETE_RAW_AFTER_PROCESSING), clips may remain.
  note({ event: 'files_after_done', files: filesMentioning(DATA_DIR, id) });

  // German and back
  await page.getByRole('button', { name: 'de', exact: true }).first().click();
  await expect(page.getByText('Signale, keine Urteile').first()).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Zeitverlauf' })).toBeVisible();
  await page.getByRole('button', { name: 'en', exact: true }).first().click();
  await expect(page.getByText('Signals, not verdicts').first()).toBeVisible();

  // Delete and check disk
  await page.getByRole('button', { name: 'Delete this call' }).click();
  await page.getByRole('button', { name: 'Delete for good' }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
  expect(filesMentioning(DATA_DIR, id)).toEqual([]);
  const gone = await page.request.get(`/api/calls/${id}`);
  expect(gone.status()).toBe(404);
});

test('console stayed clean', () => {
  // A signed-out visit probes /api/auth/me and gets 401 by design; the browser logs it as a console error.
  const unexpected = consoleBag.filter((l) => !/401 GET \/api\/auth\/me|status of 401/.test(l));
  expect(unexpected).toEqual([]);
});
