import { expect, test, type Page } from '@playwright/test';

// Covers the 2026-11-27 backend changes against the mock API (mock-api/server.mjs).
// The mock keys its failures on file names and title tokens, listed at the top of that file.

/** Alerts in the page, without Next's empty route announcer, which is also role=alert. */
const alerts = (page: Page) => page.locator('[role="alert"]:not(#__next-route-announcer__)');
const PASSWORD = 'a-long-password-1';
let seq = 0;
const uniqueEmail = (project: string, tag: string) => `${project}-${tag}-${Date.now()}-${seq++}@example.com`;

async function signup(page: Page, email: string, password = PASSWORD) {
  await page.goto('/signup');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByLabel('Invite code').fill('BETA-DEMO');
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
}

async function login(page: Page, email: string, password: string) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Log in' }).click();
}

/** fetch from inside the page, so it carries the session and csrf cookies like the app does. */
async function call<T = unknown>(page: Page, method: string, path: string, body?: unknown, extra: Record<string, string> = {}) {
  return page.evaluate(
    async ({ method, path, body, extra }) => {
      const csrf = document.cookie.split('; ').find((c) => c.startsWith('csrf='))?.slice(5) ?? '';
      const res = await fetch(`/api${path}`, {
        method,
        credentials: 'same-origin',
        headers: { 'X-CSRF-Token': csrf, ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}), ...extra },
        body: body === undefined ? undefined : typeof body === 'string' ? body : JSON.stringify(body),
      });
      const text = await res.text();
      return { status: res.status, body: text ? JSON.parse(text) : null } as { status: number; body: T };
    },
    { method, path, body, extra },
  );
}

/** Creates a call, uploads one tiny chunk and starts it. Returns the call id. */
async function startCall(page: Page, title: string) {
  const consent = { informed: true, external_party: true, terms: true };
  const created = await call<{ id: string }>(page, 'POST', '/calls', { title, language: 'en', consent });
  expect(created.status).toBe(201);
  const id = created.body.id;
  const put = await call(page, 'PUT', `/calls/${id}/chunks/0`, 'x', { 'X-Total-Chunks': '1', 'X-Filename': 'a.wav' });
  expect(put.status).toBe(200);
  const proc = await call(page, 'POST', `/calls/${id}/process`);
  expect(proc.status).toBe(202);
  return id;
}

async function waitForStatus(page: Page, id: string, status: string) {
  await expect
    .poll(async () => (await call<{ status: string }>(page, 'GET', `/calls/${id}`)).body.status, { timeout: 30_000 })
    .toBe(status);
}

async function doneCall(page: Page, title: string) {
  const id = await startCall(page, title);
  await waitForStatus(page, id, 'awaiting_counterpart');
  expect((await call(page, 'POST', `/calls/${id}/counterpart`, { speaker: 'S2' })).status).toBe(202);
  await waitForStatus(page, id, 'done');
  return id;
}

async function pickUploadFile(page: Page, name: string, title?: string) {
  await page.getByTestId('file-input').setInputFiles({ name, mimeType: 'video/mp4', buffer: Buffer.alloc(2048, 1) });
  if (title) await page.getByLabel('Call title').fill(title);
}

test('a rating after reveal is locked, shows the earlier answer and never shows an error', async ({ page }, info) => {
  await signup(page, uniqueEmail(info.project.name, 'lock'));
  const id = await doneCall(page, 'Lock call');
  const debrief = await call<{ moments: { id: string }[] }>(page, 'GET', `/calls/${id}/debrief`);
  const ids = debrief.body.moments.map((m) => m.id);
  expect(ids).toHaveLength(10);
  for (const m of ids.slice(0, 9)) expect((await call(page, 'POST', '/feedback', { moment_id: m, rating: 'yes' })).status).toBe(200);

  await page.goto(`/calls/${id}`);
  const cards = page.getByTestId('moment-card');
  await expect(cards).toHaveCount(10);
  await expect(page.getByText('9 of 10 rated')).toBeVisible();

  // Another tab or device rates the last moment, which reveals. This page is now stale.
  expect((await call(page, 'POST', '/feedback', { moment_id: ids[9], rating: 'no' })).status).toBe(200);
  const again = await call<{ detail: string }>(page, 'POST', '/feedback', { moment_id: ids[0], rating: 'no' });
  expect(again.status).toBe(409);
  expect(again.body.detail).toBe('already_revealed');

  await cards.nth(9).getByRole('button', { name: 'Yes', exact: true }).click();
  await expect(page.getByTestId('rating-locked')).toHaveCount(10);
  await expect(alerts(page)).toHaveCount(0);
  await expect(page.getByText('Rating saved')).toHaveCount(0);
  await expect(page.getByText('Random moment, for comparison').first()).toBeVisible();

  // The earlier answer is shown, read-only.
  const last = cards.nth(9);
  await expect(last.getByTestId('rating-locked')).toContainText('Your answer: No');
  for (const name of ['Yes', 'No', 'Unsure']) await expect(last.getByRole('button', { name, exact: true })).toBeDisabled();
  await expect(last.getByLabel(/Comment/)).toHaveCount(0);
  await expect(cards.nth(0).getByTestId('rating-locked')).toContainText('Your answer: Yes');
});

test('upload errors each have their own message', async ({ page }, info) => {
  await signup(page, uniqueEmail(info.project.name, 'upl'));
  await page.goto('/upload');
  await expect(page.getByRole('checkbox')).toHaveCount(3);
  for (const box of await page.getByRole('checkbox').all()) await box.check();
  const button = page.getByRole('button', { name: /Upload and analyse|Send again/ });

  const cases: [string, RegExp][] = [
    ['quota.mp4', /storage space is full/],
    ['toolong.mp4', /longer than 2 hours/],
    ['hires.mp4', /larger than 4096 pixels/],
    ['notmedia.mp4', /could not read this file as audio or video.*in a minute/],
  ];
  for (const [name, text] of cases) {
    await pickUploadFile(page, name);
    await button.click();
    const alert = alerts(page).filter({ hasText: text });
    await expect(alert).toBeVisible();
    await expect(alert).not.toContainText('2 GB');
  }

  // 429 too_many_jobs when the upload is finished and the job is started
  await pickUploadFile(page, 'busy.mp4', 'Busy [busy-process]');
  await button.click();
  await expect(alerts(page).filter({ hasText: 'Two analyses are already running. Try again in a minute.' })).toBeVisible();
  await button.click();
  await expect(page).toHaveURL(/\/calls\/[\w-]+$/);
});

test('too_many_jobs on the counterpart step shows a minute hint, then works', async ({ page }, info) => {
  await signup(page, uniqueEmail(info.project.name, 'cp'));
  await startCall(page, 'Picker [busy-counterpart]');
  await page.goto('/');
  await page.getByText('Picker [busy-counterpart]').click();
  await expect(page.getByRole('heading', { name: 'Who is the outside party?' })).toBeVisible();
  await page.getByRole('radio').nth(1).check();
  await page.getByRole('button', { name: 'This is the counterpart' }).click();
  await expect(alerts(page).filter({ hasText: 'Try again in a minute.' })).toBeVisible();
  await page.getByRole('button', { name: 'This is the counterpart' }).click();
  await expect(page.getByTestId('moment-card')).toHaveCount(10);
});

test('signup with a taken email gives the same neutral message as any failure', async ({ page }, info) => {
  const email = uniqueEmail(info.project.name, 'dup');
  await signup(page, email);
  await call(page, 'POST', '/auth/logout');
  await page.goto('/signup');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(PASSWORD);
  await page.getByLabel('Invite code').fill('BETA-DEMO');
  await page.getByRole('button', { name: 'Create account' }).click();
  const alert = alerts(page);
  await expect(alert).toHaveText('We could not create that account. Check the invite code and try again.');
  await expect(alert).not.toContainText(/already|exists|taken/i);
});

test('deleting shows progress and stays disabled until the response', async ({ page }, info) => {
  await signup(page, uniqueEmail(info.project.name, 'del'));
  const id = await startCall(page, 'Slow one [slow-delete]');
  await page.goto(`/calls/${id}`);
  await page.getByRole('button', { name: 'Delete this call' }).click();
  await page.getByRole('button', { name: 'Delete for good' }).click();
  const busy = page.getByRole('button', { name: 'Deleting' });
  await expect(busy).toBeDisabled();
  await expect(busy).toHaveAttribute('aria-busy', 'true');
  await expect(page.getByText(/up to 15 seconds/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cancel' })).toBeDisabled();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
});

test('a delete that times out shows a clear message and can be repeated', async ({ page }, info) => {
  await signup(page, uniqueEmail(info.project.name, 'hang'));
  const id = await startCall(page, 'Stuck one [hang-delete]');
  await page.goto(`/calls/${id}`);
  await page.getByRole('button', { name: 'Delete this call' }).click();
  await page.getByRole('button', { name: 'Delete for good' }).click();
  await expect(page.getByRole('button', { name: 'Deleting' })).toBeDisabled();
  // The e2e build sets a 2.5 s client timeout; the mock answers after 4 s.
  await expect(alerts(page)).toContainText('took longer than expected');
  await expect(page.getByRole('button', { name: 'Delete for good' })).toBeEnabled();
  // The mock finishes the delete on its own. The repeat then gets 404, which counts as done.
  await page.waitForTimeout(2000);
  await page.getByRole('button', { name: 'Delete for good' }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
});

test('a 401 on any request sends the user to /login with a short message', async ({ page, browser }, info) => {
  const email = uniqueEmail(info.project.name, 'out');
  await signup(page, email);
  await page.goto('/settings');
  await expect(page.getByRole('heading', { level: 1, name: 'Settings' })).toBeVisible();

  // Logging out anywhere ends every session of the user.
  const other = await browser.newContext({ baseURL: info.project.use.baseURL });
  const p2 = await other.newPage();
  await login(p2, email, PASSWORD);
  await expect(p2.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
  await p2.getByRole('button', { name: 'Log out' }).click();
  await expect(p2).toHaveURL(/\/login/);
  await other.close();

  await page.getByRole('link', { name: 'Calls', exact: true }).click();
  await expect(page).toHaveURL(/\/login\?next=.*expired=1/);
  await expect(page.getByRole('status').filter({ hasText: 'Please sign in again.' })).toBeVisible();

  // A wrong password on the login form is not a lost session and shows its own error.
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('not-the-password');
  await page.getByRole('button', { name: 'Log in' }).click();
  await expect(alerts(page)).toContainText('Email or password is wrong.');
});

test('change password: errors, success, new password works, other sessions end', async ({ page, browser }, info) => {
  const email = uniqueEmail(info.project.name, 'pw');
  const next = 'another-long-password-2';
  await signup(page, email);

  const other = await browser.newContext({ baseURL: info.project.use.baseURL });
  const p2 = await other.newPage();
  await login(p2, email, PASSWORD);
  await expect(p2.getByRole('heading', { name: 'No calls yet' })).toBeVisible();

  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Change password' })).toBeVisible();
  const change = page.getByRole('button', { name: 'Change password' });

  await page.getByLabel('Current password').fill(PASSWORD);
  await page.getByLabel('New password').fill('short');
  await change.click();
  await expect(alerts(page)).toContainText('at least 10 characters');

  await page.getByLabel('Current password').fill('wrong-current-password');
  await page.getByLabel('New password').fill(next);
  await change.click();
  await expect(alerts(page)).toContainText('Your current password is wrong.');
  await expect(page).toHaveURL(/\/settings$/);

  await page.getByLabel('Current password').fill(PASSWORD);
  await page.getByLabel('New password').fill(next);
  await change.click();
  await expect(page.getByRole('status').filter({ hasText: 'Your password was changed.' })).toBeVisible();
  await expect(page.getByLabel('New password')).toHaveValue('');
  // This browser keeps its session.
  await page.getByRole('link', { name: 'Calls', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();

  // The other browser was signed out.
  await p2.getByRole('link', { name: 'Upload', exact: true }).click();
  await p2.getByRole('link', { name: 'Calls', exact: true }).click();
  await expect(p2).toHaveURL(/expired=1/);
  await other.close();

  // German form
  await page.goto('/settings');
  await page.getByRole('button', { name: 'de', exact: true }).first().click();
  await expect(page.getByRole('heading', { name: 'Passwort ändern' })).toBeVisible();
  await page.getByRole('button', { name: 'en', exact: true }).first().click();

  // Old password no longer works, the new one does
  await page.getByRole('button', { name: 'Log out' }).click();
  await login(page, email, PASSWORD);
  await expect(alerts(page)).toContainText('Email or password is wrong.');
  await login(page, email, next);
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
});
