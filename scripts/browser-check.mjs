// Run only against a local PCP workspace with the OCF site linked to an inventory review.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import assert from 'node:assert/strict';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_PATH || 'playwright');
const port = Number(process.argv[2] || 8740);
assert([8740, 8741].includes(port));
const base = 'http://127.0.0.1:' + port;
const output = '.runtime/infinity-local/';
const browser = await chromium.launch({ args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ baseURL: base, viewport: { width: 1440, height: 940 } });
const page = await context.newPage();
const errors = [];
page.setDefaultTimeout(19000);
page.on('pageerror', (error) => errors.push(error.message));
page.on('response', (res) => {
    if (res.status() >= 400) console.log(res.status(), res.url());
});
page.on('console', (msg) => {
    if (msg.type() === 'error' && !msg.text().includes("Blocked script execution in 'about:srcdoc'"))
        console.log(msg.text().slice(0, 175));
});
const studio = '/infinity/studio/ocf';
try {
    await page.goto('/infinity');
    assert.equal(new URL(page.url()).pathname, '/login');
    await page.getByLabel('Username').fill('operator');
    await page.getByLabel('Password').fill(fs.readFileSync(output + 'operator-password', 'utf8').trim());
    await page.getByRole('button', { name: /Sign in/ }).click();
    await page.waitForURL('**/infinity');
    const row = page.locator('article').filter({ hasText: 'Outreach Christian Fellowship' });
    await row.waitFor();
    await row.getByText('ocflouisville.org', { exact: true }).waitFor();
    await page.screenshot({ path: output + 'builder.png' });
    await page.goto('/?q=www.ocflouisville.com');
    await page.getByRole('link', { name: 'Edit in Infinity' }).waitFor();
    await page.getByRole('link', { name: 'ocflouisville.org', exact: true }).click();
    await row.getByRole('link', { name: 'ocflouisville.com', exact: true }).last().click();
    await page.locator('#step-domain').getByText('ocflouisville.com').waitFor();
    await page.getByRole('link', { name: 'Edit in Infinity' }).click();
    await page.waitForURL('**' + studio);
    const frame = page.frameLocator('iframe');
    await frame.locator('html.js h1').waitFor();
    await frame.locator('h1').evaluate(async (h) => {
        await h.ownerDocument.fonts.ready;
        await Promise.all([...h.ownerDocument.images].filter((i) => i.getAttribute('src')).map((i) => i.decode()));
    });
    await page.screenshot({ path: output + 'studio.png' });
    await frame.locator('h1').click();
    await page.getByLabel('Heading *', { exact: true }).fill('Temporary editor check');
    await frame.getByText('Temporary editor check').waitFor();
    await page.getByRole('button', { name: 'Done' }).click();
    await frame.getByRole('link', { name: 'There Is Hope', exact: true }).first().click();
    await frame
        .locator('h1')
        .filter({ hasText: /Louisville,.*there is hope/i })
        .waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= 390));
    page.on('dialog', (dialog) => dialog.accept());
    await page.getByRole('link', { name: 'Back to Infinity in PCP' }).click();
    await row.waitFor();
    await page.screenshot({ path: output + 'mobile.png', fullPage: true });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= 390));
    const preview = await context.newPage();
    await preview.goto(studio + '/preview');
    await preview.locator('header .brand img[src$="OCF-Header-B.svg"]').waitFor();
    assert(!(await preview.locator('body').innerText()).includes('Temporary editor check'));
    await preview.locator('footer img[src$="OCF-Footer.svg"]').waitFor();
    await preview.goto(studio + '/preview/sermons/faith-in-the-gospel');
    assert((await preview.locator('audio').first().getAttribute('src')).startsWith(studio + '/preview/assets/'));
    await preview.close();
    await page.getByRole('link', { name: /New Fellowship site/ }).click();
    await page.getByLabel('Site name').waitFor();
    await page.keyboard.press('Escape');
    await page.getByRole('link', { name: 'Back to Infinity in PCP' }).click();
    await page.getByRole('button', { name: 'Sign out' }).click();
    await page.waitForURL('**/login');
    const check = await context.request.get(studio + '/preview/assets/church.css', { maxRedirects: 0 });
    assert.equal(check.status(), 302);
    assert.deepEqual(errors, []);
    console.log(
        'Passed operator login, Infinity, Iota review, studio navigation, isolated draft editing, preview, mobile, new site and sign out.',
    );
} finally {
    await browser.close();
}
