import { expect, test, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const SHOTS = path.join(__dirname, '..', 'screenshots');
fs.mkdirSync(SHOTS, { recursive: true });

let n = 0;
async function shot(page: Page, project: string, name: string) {
  n += 1;
  await page.screenshot({ path: path.join(SHOTS, `${project}-${String(n).padStart(2, '0')}-${name}.png`), fullPage: true });
}

test('signup, upload, rate every moment, reveal, delete', async ({ page }, info) => {
  const project = info.project.name;
  n = 0;
  const email = `${project}-${Date.now()}@example.com`;

  // Public pages
  for (const [url, heading, name] of [
    ['/how-it-works', 'How it works', 'how-it-works'],
    ['/privacy', 'Privacy', 'privacy'],
    ['/terms', 'Beta terms', 'terms'],
  ] as const) {
    await page.goto(url);
    await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible();
    await expect(page.getByTestId('legal-marker').first()).toBeVisible();
    await shot(page, project, name);
  }
  await page.goto('/how-it-works');
  await expect(page.getByText('Humans spot lies about 54% of the time')).toBeVisible();
  await expect(page.getByText('Facial movements alone do not reliably show feelings')).toBeVisible();

  // Gate sends visitors to login
  await page.goto('/upload');
  await expect(page).toHaveURL(/\/login\?next=%2Fupload/);
  await expect(page.getByRole('heading', { level: 1, name: 'Log in' })).toBeVisible();
  await shot(page, project, 'login');

  // Signup: a bad code first, then a good one
  await page.goto('/signup');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('a-long-password-1');
  await page.getByLabel('Invite code').fill('WRONG');
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'invite code' })).toContainText('invite code is not valid');
  await shot(page, project, 'signup-error');
  await page.getByLabel('Invite code').fill('BETA-DEMO');
  await page.getByRole('button', { name: 'Create account' }).click();

  // Empty list
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
  await shot(page, project, 'calls-empty');

  // Upload
  await page.getByRole('link', { name: 'Upload your first call' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Upload a call' })).toBeVisible();
  const button = page.getByRole('button', { name: 'Upload and analyse' });
  await expect(button).toBeDisabled();
  await shot(page, project, 'upload-empty');
  await page.getByTestId('file-input').setInputFiles({
    name: 'supplier-call.mp4',
    mimeType: 'video/mp4',
    buffer: Buffer.alloc(9 * 1024 * 1024, 1), // two chunks
  });
  await page.getByLabel('Call title').fill('Supplier call, March');
  const boxes = page.getByRole('checkbox');
  await expect(boxes).toHaveCount(3);
  await boxes.nth(0).check();
  await boxes.nth(1).check();
  await expect(button).toBeDisabled();
  await boxes.nth(2).check();
  await expect(button).toBeEnabled();
  await shot(page, project, 'upload-ready');
  await button.click();

  // Processing, then counterpart picker
  await expect(page).toHaveURL(/\/calls\/[\w-]+$/);
  await expect(page.getByRole('heading', { name: 'Who is the outside party?' })).toBeVisible();
  await shot(page, project, 'counterpart');
  await page.getByRole('radio').nth(1).check();
  await page.getByRole('button', { name: 'This is the counterpart' }).click();

  // Eval mode: plain cards, no cues
  await expect(page.getByText('Rate every moment. Then we show what the analysis saw.')).toBeVisible();
  const cards = page.getByTestId('moment-card');
  await expect(cards).toHaveCount(10);
  await expect(page.getByText('Confidence')).toHaveCount(0);
  await expect(page.getByText('Random moment, for comparison')).toHaveCount(0);
  await expect(page.getByText('Point to check')).toHaveCount(0);
  await shot(page, project, 'debrief-eval');

  await cards.nth(0).getByLabel(/Comment/).fill('Sounded rehearsed');
  const labels = ['Yes', 'No', 'Unsure'];
  for (let i = 0; i < 10; i++) {
    await cards.nth(i).getByRole('button', { name: labels[i % 3], exact: true }).click();
    if (i < 9) await expect(page.getByText(`${i + 1} of 10 rated`)).toBeVisible();
  }

  // Reveal
  await expect(page.getByText('Done. Here is what the analysis saw.')).toBeVisible();
  await expect(page.getByText('Random moment, for comparison')).toHaveCount(5);
  await expect(page.getByText('Confidence: High').first()).toBeVisible();
  await expect(page.getByText('They said').first()).toBeVisible();
  await expect(page.getByText('Signals, not verdicts', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Timeline' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Point to check' })).toBeVisible();
  await shot(page, project, 'debrief-revealed');

  // Timeline marker jumps to a card
  const marker = page.getByRole('button', { name: /Moment at 0:/ }).first();
  await marker.scrollIntoViewIfNeeded();
  await marker.click({ force: true });
  await page.waitForTimeout(600);

  // Copy, search, usefulness
  await page.getByRole('button', { name: 'Copy' }).first().click();
  await expect(page.getByText('Copied').first()).toBeVisible();
  await page.getByLabel('Search the transcript').fill('price');
  await expect(page.getByText('2 matches')).toBeVisible();
  await expect(page.locator('mark').first()).toBeVisible();
  await page.getByRole('button', { name: '4 out of 5' }).click();
  await expect(page.getByText('Thank you. This helps us improve the beta.')).toBeVisible();

  // German toggle persists across a reload and to the account
  await page.getByRole('button', { name: 'de', exact: true }).first().click();
  await expect(page.getByText('Signale, keine Urteile').first()).toBeVisible();
  await page.reload();
  await expect(page.getByText('Signale, keine Urteile').first()).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Zeitverlauf' })).toBeVisible();
  await shot(page, project, 'debrief-de');
  const settings = await page.evaluate(() => fetch('/api/me/settings').then((r) => r.json()));
  expect(settings.language).toBe('de');
  await page.getByRole('button', { name: 'en', exact: true }).first().click();
  await expect(page.getByText('Signals, not verdicts').first()).toBeVisible();

  // List and settings
  await page.getByRole('link', { name: 'Calls', exact: true }).click();
  await expect(page.getByText('Supplier call, March')).toBeVisible();
  await expect(page.getByText('Ready')).toBeVisible();
  await shot(page, project, 'calls-list');
  await page.getByRole('link', { name: 'Settings' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Settings' })).toBeVisible();
  await page.getByText('90 days').click();
  await expect(page.getByText('Saved', { exact: true })).toBeVisible();
  await shot(page, project, 'settings');

  // Delete the call
  await page.getByRole('link', { name: 'Calls', exact: true }).click();
  await page.getByText('Supplier call, March').click();
  await page.getByRole('button', { name: 'Delete this call' }).click();
  await expect(page.getByRole('alertdialog')).toBeVisible();
  await shot(page, project, 'delete-confirm');
  await page.getByRole('button', { name: 'Delete for good' }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
});

test('admin sees stats and can create an invite', async ({ page }, info) => {
  const project = info.project.name;
  n = 90;
  await page.goto('/login');
  await page.getByLabel('Email').fill('admin@example.com');
  await page.getByLabel('Password').fill('admin-password-1');
  await page.getByRole('button', { name: 'Log in' }).click();
  await expect(page.getByRole('link', { name: 'Admin' })).toBeVisible();
  await page.getByRole('link', { name: 'Admin' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Admin' })).toBeVisible();
  await page.getByRole('button', { name: 'Create invite' }).click();
  await expect(page.getByTestId('new-invite')).toContainText('INV-');
  await shot(page, project, 'admin');
});

test('a normal user cannot use the admin page', async ({ page }, info) => {
  const email = `${info.project.name}-plain-${Date.now()}@example.com`;
  await page.goto('/signup');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('a-long-password-1');
  await page.getByLabel('Invite code').fill('BETA-DEMO');
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('heading', { name: 'No calls yet' })).toBeVisible();
  await page.goto('/admin');
  await expect(page.getByText('This page is for administrators.')).toBeVisible();
});
