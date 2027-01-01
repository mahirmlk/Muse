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
