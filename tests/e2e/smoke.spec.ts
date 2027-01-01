import { expect, test } from '@playwright/test';

// Accounts are environment-driven so the same journeys run against the
// seeded demo workspaces (defaults) and a real staging workspace
// (E2E_OWNER_EMAIL / E2E_OPERATOR_EMAIL, see docs/Staging.md).
const ownerEmail = process.env.E2E_OWNER_EMAIL ?? 'owner@northwind.demo';
const ownerPassword = process.env.E2E_OWNER_PASSWORD ?? 'DemoPass!123';
const operatorEmail = process.env.E2E_OPERATOR_EMAIL ?? 'agent@northwind.demo';
const operatorPassword = process.env.E2E_OPERATOR_PASSWORD ?? 'DemoPass!123';

// Journey 1: home explains the product, wrong password is rejected,
// the owner can sign in.
test('home, sign-in failure, and seeded sign-in', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /evidence you can inspect/i })).toBeVisible();
  await expect(page.getByText(/never sends customer replies/i)).toBeVisible();

  await page.getByRole('link', { name: 'Sign in' }).first().click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();

  await page.getByLabel('Email').fill(ownerEmail);
  await page.getByLabel('Password').fill('WrongPass!999');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('alert').filter({ hasText: /incorrect/i })).toBeVisible();

  await page.getByLabel('Password').fill(ownerPassword);
  await page.getByRole('button', { name: 'Sign in' }).click();
  const status = page.getByRole('status', { name: 'System status' });
  await expect(status).toContainText(/Signed in as/i);
  await expect(status).toContainText(ownerEmail);
});

// Journey 2: operator signs in, works the inbox (or sees the honest
// empty state in a fresh workspace), and reaches Knowledge.
test('operator journey: inbox ticket and knowledge', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Email').fill(operatorEmail);
  await page.getByLabel('Password').fill(operatorPassword);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByText(/Signed in as/i)).toBeVisible();

  await page.getByRole('link', { name: 'Inbox' }).first().click();
  await expect(page.getByRole('heading', { name: 'Inbox' })).toBeVisible();
  await expect(page.getByText(/Last successful sync/i)).toBeVisible();

  const firstTicket = page.locator('table tbody tr td a').first();
  const emptyState = page.getByText(/No tickets match these filters/i);
  await expect
    .poll(async () => (await firstTicket.isVisible()) || (await emptyState.isVisible()), {
      timeout: 10_000,
    })
    .toBe(true);
  if (await firstTicket.isVisible()) {
    await firstTicket.click();
    await expect(page.getByText(/Ticket text/i)).toBeVisible();
    await expect(page.getByText(/Policy evidence/i)).toBeVisible();
  } else {
    await expect(page.getByText(/No tickets match these filters/i)).toBeVisible();
  }

  await page.getByRole('link', { name: 'Knowledge' }).first().click();
  await expect(page.getByRole('heading', { name: 'Knowledge' })).toBeVisible();
  await expect(page.getByText(/New draft version/).first()).toBeVisible();
});
