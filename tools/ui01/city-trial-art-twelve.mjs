// Cold sprite network load: live trial, twelve distinct occupied plots (intercepted fixture).
import {chromium} from 'playwright';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';

const layout = JSON.parse(readFileSync('apps/web/src/city-trial/anchors.json', 'utf8'));
const nord = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
const ids = ['generator', 'command_center', 'housing', 'barracks', 'coal_mine', 'iron_mine', 'warehouse',
  'greenhouse', 'guard_tower', 'oil_derrick', 'fortification', 'heating_station'];
const payload = structuredClone(nord);
payload.clock = {...payload.clock, paused: true};
payload.plots = layout.plots.map((anchor, i) => ({
  number: anchor.number, ring: anchor.ring, building: ids[i], level: 1, unlocked: true,
  quotes: [], condition: 1000, temperature_centi: -1400, workers: 3, repair_quote: null,
}));
payload.jobs = [];

const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4193, strictPort: true},
});
const results = [];
for (const dpr of [1, 2]) {
  const requests = [];
  const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
  const page = await browser.newPage({viewport: {width: 1672, height: 941}, deviceScaleFactor: dpr});
  page.on('response', async res => {
    const url = res.url();
    if (!/\.(webp|png|svg)(\?|$)/.test(url)) return;
    let bytes = 0;
    try { bytes = (await res.body()).length; } catch { /* detached */ }
    requests.push({url: new URL(url).pathname, status: res.status(), bytes: res.status() === 304 ? 0 : bytes});
  });
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) {
      return route.fulfill({json: {email: 'art@x', csrf: 'z', role: 'player'}});
    }
    if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
      return route.fulfill({json: [{id: payload.world.id, name: payload.world.name, joined: true, mode: 'public', speed: 5}]});
    }
    if (path.endsWith('/city')) return route.fulfill({json: payload});
    if (path.endsWith('/season')) return route.fulfill({json: {phase: 'awakening', end_us: payload.clock.game_us + 1e10, successor_id: null, archived: false}});
    return route.fulfill({json: []});
  });
  await page.goto('http://127.0.0.1:4193/', {waitUntil: 'domcontentloaded', timeout: 60000});
  await page.evaluate(id => localStorage.setItem('ironwinter-world:art@x', id), payload.world.id);
  await page.reload();
  await page.getByRole('button', {name: /UI-03A/}).click();
  await page.locator('.trial-playable').waitFor();
  await page.evaluate(() => { const d = document.querySelector('.trial-diagnostics'); if (d) d.open = false; });
  await page.locator('.trial-lot img').evaluateAll(nodes => Promise.all(nodes.map(img => img.decode())));
  const spriteReq = requests.filter(r => (r.url || '').includes('--city--'));
  const terrainReq = requests.filter(r => (r.url || '').includes('terrain-v2--'));
  const total = requests.reduce((n, r) => n + r.bytes, 0);
  results.push({dpr, spriteRequests: spriteReq.length, terrainRequests: terrainReq.length,
    spriteBytes: spriteReq.reduce((n, r) => n + r.bytes, 0), terrainBytes: terrainReq.reduce((n, r) => n + r.bytes, 0),
    totalBytes: total, plotsWithImg: await page.locator('.trial-lot img').count()});
  assert.equal(await page.locator('.trial-lot img').count(), 12);
  assert.ok(spriteReq.length >= 10, 'expected per-sprite HTTP requests at ' + dpr + 'x');
  assert(total <= 2048 * 1024, `${dpr}x twelve-building plate ${total} B exceeds 2 MiB`);
  await browser.close();
}
server.httpServer.close();
console.log(JSON.stringify({intercepted: true, results}, null, 2));