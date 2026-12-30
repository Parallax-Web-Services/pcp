// Exercise guidance and copying offline. All public DNS observations below are fixtures.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_PATH || 'playwright');
const browser = await chromium.launch();
try {
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const alias = 'www.example.org';
    const root = 'example.org';
    const checks = {
        [root]: { state: 'missing', destination: { expected: ['8.8.8.8', '2001:4860:4860::8888'] } },
        [alias]: { state: 'empty', destination: { expected: ['1.1.1.1'] } },
    };
    const dialog = readFileSync('resources/views/partials/site-domains.blade.php', 'utf8').match(/<dialog[\s\S]*?<\/dialog>/)[0];
    const rows = [root, alias].map(host => `<tr><td>
        <button data-dns-setup="${host}" hidden>Set up DNS</button>
        <div data-dns-url="/check/${host}"><span data-dns-state></span>
        <button data-recheck hidden></button><div data-dns-addresses></div></div>
        </td></tr>`).join('');
    const refreshes = [];
    await page.route('**/*', route => {
        const path = new URL(route.request().url()).pathname;
        if (path === '/') return route.fulfill({ contentType: 'text/html',
            body: `<meta charset="utf-8"><meta name="csrf-token" content="test"><table>${rows}</table>${dialog}` });
        const host = path.slice('/check/'.length);
        if (!path.startsWith('/check/') || !Object.hasOwn(checks, host)) {
            errors.push(path);
            return route.abort();
        }
        if (route.request().method() === 'POST') refreshes.push(host);
        return route.fulfill({ json: checks[host] });
    });
    await page.goto('https://panel.invalid/');
    await page.addStyleTag({ path: 'public/style.css' });
    await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {
        value: { writeText(value) { window.copied = value; } }
    }));
    await page.addScriptTag({ path: 'public/workspace.js' });
    const plan = page.locator('[data-dns-plan]');
    const open = async host => page.click(`[data-dns-setup="${host}"]`);
    const recheck = async (data, message) => {
        checks[alias] = data;
        await page.click('[data-check-again]');
        await plan.getByText(message).waitFor();
        assert.equal(await plan.locator('code').count(), 0);
    };
    await open(root);
    await plan.getByText('@', { exact: true }).waitFor();
    assert.deepEqual(await plan.locator('code').allTextContents(), ['@', root, '8.8.8.8', '2001:4860:4860::8888']);
    await page.getByRole('button', { name: 'Copy A 8.8.8.8' }).click();
    assert.equal(await page.evaluate(() => window.copied), '8.8.8.8');
    await page.keyboard.press('Escape');
    await page.setViewportSize({ width: 360, height: 680 });
    await open(alias);
    await plan.getByText('www', { exact: true }).waitFor();
    assert.deepEqual(await plan.locator('code').allTextContents(), ['www', alias, '1.1.1.1']);
    assert(await page.locator('dialog').evaluate(el => el.scrollWidth <= el.clientWidth));
    const expected = ['1.1.1.1'];
    checks[alias] = { state: 'resolved', addresses: [...expected, '2001:4860:4860::8888'],
        destination: { expected, displayStatus: 'mixed' } };
    await page.click('[data-check-again]');
    await plan.getByText('AAAA · 2001:4860:4860::8888').waitFor();
    assert.deepEqual(await plan.locator('code').allTextContents(), ['www', alias, '1.1.1.1']);
    await recheck({ state: 'unknown' }, /lookup did not complete/);
    await recheck({ state: 'resolved', destination: { expected: [] } }, /No confirmed destination/);
    await recheck({ state: 'partial', destination: { expected } }, /incomplete answers/);
    await recheck({ state: 'resolved', destination: { expected }, addresses: ['8.8.8.8'],
        responses: { Google: { A: { cnames: ['proxy.example.org'] } } } }, /CNAME points to proxy.example.org/);
    await recheck({ state: 'resolved', addresses: expected, destination: {
        expected, displayStatus: 'https_error', https: [{ address: expected[0], error: 'tls' }]
    } }, /Check the certificate/);
    await recheck({ state: 'resolved', addresses: expected, destination: {
        expected, displayStatus: 'match', https: [{ address: expected[0], code: 200, certificateExpiresAt: '2045-05-01T00:00:00Z' }]
    } }, /Earliest certificate expiry 2045-05-01/);
    assert.deepEqual(refreshes, Array(7).fill(alias));
    assert.deepEqual(errors, []);
    console.log('Domain setup browser checks passed.');
} finally {
    await browser.close();
}
