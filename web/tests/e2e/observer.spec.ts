import { expect, test } from '@playwright/test';

// ---------------------------------------------------------------------------
// Test 1: Core hash navigation across 1024x768 & 1920x1080
// ---------------------------------------------------------------------------

test('desktop 1024x768 & 1920x1080 render real world snapshot and navigate hash routes', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto('/#/');
  await expect(page.locator('canvas[aria-label="Genesis 2D world map"]')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'GENESIS AI' })).toBeVisible();

  await page.goto('/#/citizens');
  await expect(page.getByRole('heading', { name: /Citizens/i })).toBeVisible();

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

// ---------------------------------------------------------------------------
// Test 2: All domain sub-routes (/settlements, /economy, /society, /politics, /about)
// ---------------------------------------------------------------------------

test('all domain sub-routes render at 1280x800', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));
  await page.setViewportSize({ width: 1280, height: 800 });

  await page.goto('/#/settlements');
  await expect(page.getByRole('heading', { name: /Settlements/i })).toBeVisible();

  await page.goto('/#/economy');
  await expect(page.getByRole('heading', { name: /Open Market Orders/i })).toBeVisible();
  await expect(page.getByRole('heading', { name: /Daily Economic History/i })).toBeVisible();

  await page.goto('/#/society');
  await expect(page.getByRole('heading', { name: /Cultures & Belief Groups/i })).toBeVisible();

  await page.goto('/#/politics');
  await expect(page.getByRole('heading', { name: /Institutions/i })).toBeVisible();
  await expect(page.getByRole('heading', { name: /Enacted Laws/i })).toBeVisible();

  await page.goto('/#/about');
  await expect(page.getByRole('heading', { name: /About Genesis AI/i })).toBeVisible();

  expect(errors).toEqual([]);
});

// ---------------------------------------------------------------------------
// Test 3: /citizens/:id citizen detail route
// ---------------------------------------------------------------------------

test('citizen detail route renders profile, needs, and chronicle', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));
  await page.setViewportSize({ width: 1280, height: 800 });

  await page.goto('/#/citizens/c_000001');
  await expect(page.getByText(/ID c_000001/)).toBeVisible({ timeout: 5000 });
  await expect(page.getByRole('heading', { name: /Needs & Health/i })).toBeVisible();
  await expect(page.getByRole('heading', { name: /Personal Chronicle/i })).toBeVisible();

  expect(errors).toEqual([]);
});

// ---------------------------------------------------------------------------
// Test 4: Canvas2D fallback when WebGL is disabled
// ---------------------------------------------------------------------------

test('Canvas2D fallback renders when WebGL is disabled', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));
  await page.setViewportSize({ width: 1280, height: 800 });

  await page.addInitScript(() => {
    (window as unknown as { __GENESIS_DISABLE_WEBGL__?: boolean }).__GENESIS_DISABLE_WEBGL__ = true;
  });

  await page.goto('/#/');
  await expect(page.locator('canvas[aria-label="Genesis 2D world map"]')).toBeVisible({ timeout: 10000 });
  await expect(page.getByRole('heading', { name: 'GENESIS AI' })).toBeVisible();
  expect(errors).toEqual([]);
});

// ---------------------------------------------------------------------------
// Test 5: Minimum viewport 1024x768 across all 11 routes
// ---------------------------------------------------------------------------

test('all 11 routes render without crash at minimum 1024x768', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));
  await page.setViewportSize({ width: 1024, height: 768 });

  const routes = [
    { path: '/#/', check: 'canvas' },
    { path: '/#/citizens', check: 'heading' },
    { path: '/#/citizens/c_000001', check: 'heading' },
    { path: '/#/settlements', check: 'heading' },
    { path: '/#/economy', check: 'heading' },
    { path: '/#/society', check: 'heading' },
    { path: '/#/politics', check: 'heading' },
    { path: '/#/technology', check: 'heading' },
    { path: '/#/history', check: 'heading' },
    { path: '/#/creator', check: 'heading' },
    { path: '/#/about', check: 'heading' },
  ];

  for (const { path, check } of routes) {
    await page.goto(path);
    if (check === 'canvas') {
      await expect(page.locator('canvas[aria-label="Genesis 2D world map"]')).toBeVisible({ timeout: 10000 });
      await expect(page.locator('[aria-label="World minimap"]')).toBeVisible({ timeout: 10000 });
    } else {
      await expect(page.getByRole('heading').first()).toBeVisible({ timeout: 5000 });
    }
  }
  expect(errors).toEqual([]);
});

// ---------------------------------------------------------------------------
// Test 6: NavRail links + TopBar
// ---------------------------------------------------------------------------

test('NavRail contains all primary navigation links', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/#/');
  await expect(page.getByRole('heading', { name: 'GENESIS AI' })).toBeVisible();

  for (const label of ['Citizens', 'Settlements', 'Economy', 'Society', 'Politics', 'Technology', 'History', 'Creator', 'About']) {
    await expect(page.getByRole('link', { name: label })).toBeVisible({ timeout: 5000 });
  }
});

// ---------------------------------------------------------------------------
// Test 7: Stale snapshot & Extinct world status banners (§16, §19)
// ---------------------------------------------------------------------------

test('displays stale banner when schedule enabled and snapshot is overdue', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.route('**/data/manifest.json*', async (route) => {
    const resp = await route.fetch();
    const json = await resp.json();
    json.schedule_enabled = true;
    json.status = 'running';
    json.last_success_utc = '2020-01-01T00:00:00Z';
    await route.fulfill({ response: resp, json });
  });

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/#/');
  await expect(page.getByText(/older than 2 nominal intervals/i)).toBeVisible({ timeout: 5000 });
  expect(errors).toEqual([]);
});

test('displays extinct world badge cleanly without crash', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.route('**/data/manifest.json*', async (route) => {
    const resp = await route.fetch();
    const json = await resp.json();
    json.status = 'extinct';
    json.metrics.population = 0;
    await route.fulfill({ response: resp, json });
  });

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/#/');
  await expect(page.getByText('extinct', { exact: true })).toBeVisible({ timeout: 5000 });
  await expect(page.getByText('Pop: 0')).toBeVisible();
  expect(errors).toEqual([]);
});

// ---------------------------------------------------------------------------
// Test 8: prefers-reduced-motion support
// ---------------------------------------------------------------------------

test('no crash with prefers-reduced-motion media query', async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 800 },
    reducedMotion: 'reduce',
  });
  const page = await context.newPage();
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.goto('/#/');
  await expect(page.locator('canvas[aria-label="Genesis 2D world map"]')).toBeVisible({ timeout: 10000 });
  expect(errors).toEqual([]);
  await context.close();
});
