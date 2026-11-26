import { expect, test } from '@playwright/test';

test('desktop 1024x768 & 1920x1080 render real world snapshot and navigate hash routes', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto('/#/');
  await expect(page.locator('canvas[aria-label="Genesis 2D world map"]')).toBeVisible();
  await expect(page.getByText('GENESIS AI')).toBeVisible();

  await page.goto('/#/citizens');
  await expect(page.getByRole('heading', { name: /Citizens/i })).toBeVisible();

  // Direct hash reload works
  await page.reload();
  await expect(page.getByRole('heading', { name: /Citizens/i })).toBeVisible();

  await page.goto('/#/technology');
  await expect(page.getByRole('heading', { name: /Technology Progression DAG/i })).toBeVisible();

  await page.goto('/#/creator');
  await expect(page.getByRole('heading', { name: /Creator Console/i })).toBeVisible();

  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto('/#/history');
  await expect(page.getByRole('heading', { name: /World Chronicle/i })).toBeVisible();

  expect(errors).toEqual([]);
});
