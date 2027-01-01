import { expect, test } from '@playwright/test';

// Phase 0 journey: home explains the product, wrong password is rejected,
// seeded owner can sign in. Later phases extend this file per phase.
test('home, sign-in failure, and seeded sign-in', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /evidence you can inspect/i })).toBeVisible();
  await expect(page.getByText(/never sends customer replies/i)).toBeVisible();

  await page.getByRole('link', { name: 'Sign in' }).first().click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();

  await page.getByLabel('Email').fill('owner@northwind.demo');
  await page.getByLabel('Password').fill('WrongPass!999');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('alert').filter({ hasText: /incorrect/i })).toBeVisible();

  await page.getByLabel('Password').fill('DemoPass!123');
  await page.getByRole('button', { name: 'Sign in' }).click();
  const status = page.getByRole('status', { name: 'System status' });
  await expect(status).toContainText(/Signed in as/i);
  await expect(status).toContainText(/owner@northwind\.demo/);
});

test('operator journey: inbox ticket and knowledge', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Email').fill('agent@northwind.demo');
  await page.getByLabel('Password').fill('DemoPass!123');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByText(/Signed in as/i)).toBeVisible();

  await page.getByRole('link', { name: 'Inbox' }).click();
  await expect(page.getByRole('heading', { name: 'Inbox' })).toBeVisible();
  await expect(page.getByText(/Last successful sync/i)).toBeVisible();
  await page.locator('table tbody tr').first().locator('a').click();
  await expect(page.getByText(/Ticket text/i)).toBeVisible();
  await expect(page.getByText(/Policy evidence/i)).toBeVisible();

  await page.getByRole('link', { name: 'Knowledge' }).click();
  await expect(page.getByRole('heading', { name: 'Knowledge' })).toBeVisible();
  await expect(page.getByText(/Shipping windows/).first()).toBeVisible();
});
