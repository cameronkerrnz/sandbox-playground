// Usage: npx playwright test-demo.mjs <screenshot-name> <target-url>
import { chromium } from 'playwright';

const screenshotName = process.argv[2] || 'demo-screenshot';
const targetUrl = process.argv[3] || 'https://example.com';

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });

  console.log('Loading demo UI...');
  await page.goto('http://localhost:8080/', { waitUntil: 'networkidle' });

  console.log(`Submitting URL: ${targetUrl}`);
  await page.fill('#url-input', targetUrl);
  await page.click('#go-btn');

  // The app polls /api/status every 2s and updates .status-badge text to
  // "Completed" or "Failed" for each sandbox. Wait until every badge on
  // the page has reached a terminal state (up to 5 minutes).
  console.log('Waiting for all sandboxes to finish...');
  await page.waitForFunction(() => {
    const badges = document.querySelectorAll('.status-badge');
    if (badges.length === 0) return false;
    return Array.from(badges).every(b => {
      const text = b.textContent.trim();
      return text === 'Completed' || text === 'Failed';
    });
  }, null, { timeout: 300_000, polling: 2000 });

  console.log('All sandboxes finished.');

  // Brief pause for screenshots/images to finish loading
  await page.waitForTimeout(2000);

  const path = `${screenshotName}.png`;
  await page.screenshot({ path, fullPage: true });
  console.log(`Screenshot saved: ${path}`);

  await browser.close();
})();
