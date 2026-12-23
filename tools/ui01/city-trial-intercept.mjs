// Intercepted city payloads for UI-03G edge states (each case labelled intercepted).
import {chromium} from 'playwright';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';

const base = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
base.clock = {...base.clock, paused: true};
const email = 'intercept@ui02.example.com';
const identity = {email, csrf: 'z', role: 'player'};
const season = {phase: 'awakening', end_us: base.clock.game_us + 86400000000, successor_id: null, archived: false};
let payload = structuredClone(base);
let posts = [];
let pendingKey = null;
let failNext = false;
let constructionFailCount = 0;

function job(overrides) {
  return {id: '11111111-1111-4111-8111-111111111111', plot: 0, building: 'generator', target_level: 2,
    kind: 'construction', status: 'active', started_us: base.clock.game_us, due_us: base.clock.game_us + 36000000000,
    paused_reason: null, remaining_work_us: null, cost: {steel: 100000, components: 5000}, ...overrides};
}

const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4191, strictPort: true},
});
const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const page = await browser.newPage({viewport: {width: 1672, height: 941}});
await page.route('**/api/v1/**', async route => {
  const path = new URL(route.request().url()).pathname;
  if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) return route.fulfill({json: identity});
  if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
    return route.fulfill({json: [{id: base.world.id, name: base.world.name, joined: true, mode: 'public', speed: 5}]});
  }
  if (path.endsWith('/city')) return route.fulfill({json: payload});
  if (path.endsWith('/season')) return route.fulfill({json: season});
  if (path.includes('/quests') || path.includes('/standings') || path.includes('/ledger')) return route.fulfill({json: []});
  if (route.request().method() === 'POST') {
    const req = route.request();
    posts.push({path: new URL(req.url()).pathname, body: JSON.parse(req.postData() || '{}'),
      key: req.headers()['idempotency-key']});
    if (failNext) {
      failNext = false;
      return route.abort('failed');
    }
  }
  if (path.includes('/construction') || path.includes('/repair') || path.includes('/cancel')) {
    const key = route.request().headers()['idempotency-key'];
    if (constructionFailCount > 0 && path.includes('/construction')) {
      constructionFailCount--;
      if (key) pendingKey = key;
      return route.fulfill({status: 503, json: {detail: 'unavailable'}});
    }
    return route.fulfill({json: {status: 'accepted', result: {}, revision: payload.clock.revision + 1}});
  }
  return route.fulfill({json: {}});
});
async function liveTrial() {
  await page.evaluate(({id, em}) => localStorage.setItem('ironwinter-world:' + em, id), {id: base.world.id, em: email});
  await page.reload();
  await page.getByRole('button', {name: /UI-03A/}).click();
  await page.locator('.trial-playable').waitFor();
  await page.evaluate(() => { const d = document.querySelector('.trial-diagnostics'); if (d) d.open = false; });
}
await page.goto('http://127.0.0.1:4191/');
await liveTrial();
posts = [];

const quote = {building: 'housing', target_level: 1, cost: {steel: 150000, components: 5000},
  duration_us: 60000000, research_requirement: null, research_unlocked: true};
payload = structuredClone(base);
payload.plots = payload.plots.map(p => ({
  ...p, unlocked: true, building: p.number >= 2 ? null : p.building, level: p.number >= 2 ? 0 : p.level,
  quotes: p.number >= 2 ? [quote] : (p.quotes || [quote]),
}));
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
for (const n of [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]) {
  await page.locator(`[data-plot="${n}"] .trial-pin`).click({force: true});
  posts = [];
  const btn = page.locator('.trial-plot-panel form button').last();
  await btn.waitFor({state: 'visible'});
  if (await btn.isEnabled()) {
    await btn.click({force: true});
    assert.equal(posts.length, 1, 'plot ' + n);
    assert.equal(posts[0].body.plot, n, 'plot number in POST');
  }
}
console.log('intercept: twelve plot POST targets');

payload = structuredClone(base);
payload.plots = payload.plots.map(p => p.number === 11 ? {...p, unlocked: false, quotes: []} : p);
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="11"] .trial-pin').click({force: true});
assert.equal(await page.locator('.trial-plot-panel button').filter({hasText: /construction|budow|upgrade|rozbud/i}).count(), 0);
console.log('intercept: locked plot');

payload = structuredClone(base);
payload.balances = {...payload.balances, steel: 0};
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="2"] .trial-pin').click({force: true});
posts = [];
const bad = page.locator('.trial-plot-panel form button').last();
assert.ok(await bad.isDisabled());
await bad.evaluate(b => b.click());
assert.equal(posts.length, 0);
console.log('intercept: insufficient resources');

payload = structuredClone(base);
payload.catching_up = true;
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="2"] .trial-pin').click({force: true});
assert.ok(await page.locator('.trial-plot-panel form button').last().isDisabled());
console.log('intercept: stale catching_up blocks actions');

payload = structuredClone(base);
payload.plots = payload.plots.map(p => p.number === 1 ? {
  ...p, condition: 600, repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000},
} : p);
payload.jobs = [];
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="1"] .trial-pin').click({force: true});
assert.ok(await page.locator('.trial-plot-panel .repair-form button').isEnabled());
posts = [];
await page.locator('.trial-plot-panel .repair-form button').click();
assert.equal(posts.length, 1);
assert.ok(posts[0].path.endsWith('/city/repair'));
console.log('intercept: damaged repair');

payload = structuredClone(base);
payload.plots = payload.plots.map(p => p.number === 4 ? {...p, building: 'coal_mine', level: 1, workers: 2} : p);
payload.jobs = [job({plot: 4, building: 'coal_mine', target_level: 2, paused_reason: 'workforce', remaining_work_us: 12000000000})];
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="4"] .trial-pin').click({force: true});
assert.match(await page.locator('.trial-plot-panel .timer').innerText(), /Paused|Wstrzymano/i);
console.log('intercept: paused workforce');

constructionFailCount = 2;
pendingKey = null;
payload = structuredClone(base);
await page.evaluate(() => sessionStorage.clear());
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="2"] .trial-pin').click({force: true});
posts = [];
const btn = page.locator('.trial-plot-panel form button').last();
await btn.click({force: true});
const retryBtn = page.locator('.command-feedback button').filter({hasText: /retry|ponów|oryginal/i});
await retryBtn.waitFor({state: 'visible', timeout: 15000});
assert.equal(posts.length, 2, 'client auto-retry after first 503');
const key = posts[0].key;
assert.ok(posts.every(p => p.key === key));
const manual = page.waitForResponse(r => r.request().method() === 'POST' && r.url().includes('/city/construction'));
await retryBtn.click();
await manual;
assert.equal(posts.filter(p => p.key === key).length, 3);
console.log('intercept: uncertain retry same idempotency key');

failNext = true;
posts = [];
await page.locator('[data-plot="2"] .trial-pin').click({force: true});
const construct = page.locator('.trial-plot-panel form button').last();
await construct.click({force: true}).catch(() => {});
assert.ok(posts.length <= 1);
console.log('intercept: connection failure during command');

server.httpServer.close();
await browser.close();
console.log('intercept harness OK');