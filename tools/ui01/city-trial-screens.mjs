// Review screenshots: live playable view, diagnostics collapsed.
import {chromium, firefox} from 'playwright';
import {createRequire} from 'node:module';
import {mkdirSync, readFileSync} from 'node:fs';
import {randomBytes} from 'node:crypto';
import {spawnSync} from 'node:child_process';

const store = process.env.UI03G_SCREEN_STORE || '/cursor/stores/bot/ironwinter-ui-03g-2026-12-23';
mkdirSync(store, {recursive: true});
const baseRoot = process.env.IW_CLASSIC_BASE || '/tmp/iw-ui03g-base';
const nord = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));

const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4188, strictPort: true,
    proxy: {'/api': {target: 'http://127.0.0.1:8193', ws: true}}},
});
const basePreview = createRequire(import.meta.url)(baseRoot + '/apps/web/node_modules/vite');
let beforeServer;
const player = 'shots' + Date.now() + '@ui03.example.com', password = randomBytes(16).toString('hex');
const collapse = async page => page.evaluate(() => { const d = document.querySelector('.trial-diagnostics'); if (d) d.open = false; });

async function authJoin(page, lang, world) {
  await page.goto('http://127.0.0.1:4188/');
  await page.locator('.language select').selectOption(lang);
  await page.locator('[name=email]').fill(player);
  await page.locator('[name=password]').fill(password);
  await page.locator('[value=register]').click();
  await page.waitForResponse(r => r.url().endsWith('/auth/register'), {timeout: 15000});
  const res = page.waitForResponse(async r => r.url().endsWith('/city') && r.status() === 200, {timeout: 30000});
  await page.locator('[value=login]').click();
  await page.locator('.world-card').filter({hasText: world}).locator('button').click();
  await page.locator('.join-panel input').fill('Shot ' + world);
  await page.locator('.join-panel [type=submit]').click();
  return await (await res).json();
}
async function openTrial(page) {
  await page.locator('.world-line').waitFor();
  await page.getByRole('button', {name: /UI-03A/}).waitFor({timeout: 30000});
  await page.getByRole('button', {name: /UI-03A/}).click();
  await page.locator('.trial-plot-panel').waitFor();
  await collapse(page);
}
async function shot(page, name) {
  await page.locator('.trial img').evaluateAll(nodes => Promise.all(nodes.map(img => img.decode().catch(() => {}))));
  await page.screenshot({path: store + '/' + name + '.png', fullPage: true});
}

// Current after captures + real-world states
const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const page = await browser.newPage({viewport: {width: 1672, height: 941}});
const nordCity = await authJoin(page, 'pl', 'Nordhafen');
await openTrial(page);
await shot(page, 'after-1672-pl');
const empty = page.locator('.trial-lot[data-locked=false]').filter({hasNot: page.locator('img')}).first();
await empty.click();
await shot(page, 'build-panel-empty');
await page.getByRole('button', {name: /back|klasycz/i}).click();
await page.locator('.plot-grid').waitFor();
await shot(page, 'classic-after-1672');

await page.getByRole('button', {name: /worlds|serwery/i}).click();
await page.locator('.world-card').filter({hasText: 'Nordhafen'}).locator('button').click();
await page.locator('.world-line').waitFor();
await openTrial(page);
await page.evaluate(() => {
  const d = document.querySelector('.trial-diagnostics');
  if (d) { d.open = true; d.querySelector('[name=fallback]')?.click(); d.open = false; }
});
await page.locator('[data-plot="2"]').click();
await shot(page, 'no-artwork-fallback');

for (const [engine, width, height, lang, tag] of [
  [chromium, 1280, 800, 'en', '1280-en'],
  [chromium, 768, 1024, 'pl', '768-board'],
  [firefox, 390, 844, 'en', '390-board'],
]) {
  const b = await engine.launch(engine === chromium ? {channel: 'msedge', args: ['--no-proxy-server']} : {});
  const p = await b.newPage({viewport: {width, height}});
  const ep = 'vp' + Date.now() + tag + '@ui03.example.com';
  await p.goto('http://127.0.0.1:4188/');
  await p.locator('.language select').selectOption(lang);
  await p.locator('[name=email]').fill(ep);
  await p.locator('[name=password]').fill(password);
  await p.locator('[value=register]').click();
  await p.waitForResponse(r => r.url().endsWith('/auth/register'));
  const cityWait = p.waitForResponse(async r => r.url().endsWith('/city') && r.status() === 200, {timeout: 30000});
  await p.locator('[value=login]').click();
  await p.locator('.world-card').filter({hasText: 'Nordhafen'}).locator('button').click();
  await p.locator('.join-panel input').fill('Shot ' + tag);
  await p.locator('.join-panel [type=submit]').click();
  await cityWait;
  await openTrial(p);
  await p.screenshot({path: store + '/' + tag + '.png', fullPage: true});
  const plot = p.locator('[data-plot="2"]');
  await plot.click();
  await collapse(p);
  await p.screenshot({path: store + '/' + tag + '-panel.png', fullPage: true});
  await b.close();
}
await browser.close();
server.httpServer.close();
console.log('screens saved to', store);