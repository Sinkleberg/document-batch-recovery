import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';

const [module, executablePath, png] = process.argv.slice(2);
if (!module || !executablePath || !png) {
  throw new Error('Usage: node capture.mjs <Playwright module> <Chromium executable> <PNG output>');
}
const { chromium } = createRequire(import.meta.url)(resolve(module));
const browser = await chromium.launch({ executablePath, headless: true, args: ['--disable-gpu'] });
const url = new URL('./index.html', import.meta.url).href;
const errors = [];
const requests = [];
const widths = [];

async function open(options) {
  const context = await browser.newContext({ offline: true, ...options });
  await context.route(/^https?:\/\//, async route => {
    requests.push(route.request().url());
    await route.abort();
  });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => {
    if (message.type() === 'error') errors.push(message.text());
  });
  await page.goto(url);
  return page;
}

async function noOverflow(page) {
  const width = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth }));
  assert.ok(width.document <= width.viewport);
  widths.push(width);
}

try {
  const desktop = await open({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  const stats = await desktop.evaluate(() => ({
    summary: window.batchReport.summary, proof: window.batchReport.proof, rowCounts: window.batchReport.counts,
  }));
  assert.equal(stats.summary.pages, 1000);
  assert.equal(await desktop.locator('#title-count').innerText(), '1,000');
  assert.equal(await desktop.locator('#checkpoint').innerText(), '523');
  assert.equal(await desktop.locator('#resume').innerText(), '477');
  assert.equal(await desktop.locator('#replay').innerText(), '0');
  assert.equal(await desktop.locator('#false').innerText(), String(stats.summary.false_clears));
  assert.equal(await desktop.locator('.excerpt img').count(), 2);
  const realCrops = await desktop.locator('.excerpt img').evaluateAll(images =>
    images.every(img => img.complete && img.naturalWidth > 80 && img.naturalHeight > 20));
  assert.equal(realCrops, true);
  const mapped = await desktop.locator('.excerpt span').evaluateAll(marks =>
    marks.every(box => box.offsetWidth > 9 && box.offsetHeight > 12));
  assert.equal(mapped, true);
  const foot = await desktop.locator('.foot').boundingBox();
  assert.ok(foot.y + foot.height < 900, 'Full desktop overview must fit in the capture');
  await noOverflow(desktop);
  await desktop.locator('#show-queue').focus();
  await desktop.keyboard.press('Enter');
  assert.equal(await desktop.locator('#show-queue').getAttribute('aria-pressed'), 'true');
  assert.equal(await desktop.locator('#queue-items article').count(), stats.rowCounts.HOLD + stats.rowCounts.DUPLICATE);
  await desktop.getByLabel('Show', { exact: true }).selectOption('DUPLICATE');
  assert.equal(await desktop.locator('#queue-items article').count(), stats.rowCounts.DUPLICATE);
  await desktop.locator('#show-overview').click();
  await desktop.evaluate(() => document.activeElement.blur());
  await desktop.mouse.move(3, 3);

  const mobile = await open({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await noOverflow(mobile);
  await mobile.locator('#show-queue').tap();
  await mobile.getByLabel('Show', { exact: true }).selectOption('HOLD');
  assert.equal(await mobile.locator('#queue-items article').count(), stats.rowCounts.HOLD);
  await noOverflow(mobile);
  assert.deepEqual(errors, []);
  assert.deepEqual(requests, []);
  await desktop.screenshot({ path: png, animations: 'disabled' });
  const image = readFileSync(png);
  assert.deepEqual([image.readUInt32BE(16), image.readUInt32BE(20)], [2880, 1800]);
  console.log(JSON.stringify({ desktop: '1440x900', mobile: '390x844', png: '2880x1800', keyboard: 'passed',
    touch: 'passed', browserErrors: errors.length, networkRequests: requests.length, widths, cropCount: 2,
    queueHolds: stats.rowCounts.HOLD, queueDuplicates: stats.rowCounts.DUPLICATE }));
} finally {
  await browser.close();
}
