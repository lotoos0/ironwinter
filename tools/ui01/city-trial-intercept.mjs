// Intercepted city payloads for UI-03G edge states (marked: intercepted).
import {chromium} from 'playwright';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';

const base = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
const email = 'intercept@ui02.example.com';
const identity = {email, csrf: 'z', role: 'player'};
const season = {phase: 'awakening', end_us: base.clock.game_us + 86400000000, successor_id: null, archived: false};
let payload = structuredClone(base);
let posts = [];

const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4191, strictPort: true},
});
const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const page = await browser.newPage({viewport: {width: 1672, height: 941}});
page.on('request', r => {
  if (r.method() !== 'POST') return;
  posts.push({path: new URL(r.url()).pathname, body: JSON.parse(r.postData() || '{}')});
});
await page.route('**/api/v1/**', async route => {
  const path = new URL(route.request().url()).pathname;
  if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) return route.fulfill({json: identity});
  if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
    return route.fulfill({json: [{id: base.world.id, name: base.world.name, joined: true, mode: 'public', speed: 5}]});
  }
  if (path.endsWith('/city')) return route.fulfill({json: payload});
  if (path.endsWith('/season')) return route.fulfill({json: season});
  if (path.includes('/quests') || path.includes('/standings') || path.includes('/ledger')) return route.fulfill({json: []});
  if (path.includes('/construction') || path.includes('/repair') || path.includes('/cancel') || path.includes('/survival')) {
    return route.fulfill({json: {status: 'accepted', revision: payload.clock.revision + 1}});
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

// construction targets plot number (intercepted accept)
await page.locator('[data-plot="2"]').click();
await page.locator('.trial-plot-panel form button').last().click({force: true});
assert.equal(posts.length, 1);
assert.equal(posts[0].body.plot, 2);
console.log('intercept: construction plot number');
posts = [];

// locked plot: no construct control
payload = structuredClone(base);
payload.plots = payload.plots.map(p => p.number === 11 ? {...p, unlocked: false, quotes: []} : p);
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="11"]').click();
assert.equal(await page.locator('.trial-plot-panel button').filter({hasText: /construction|budow|upgrade|rozbud/i}).count(), 0);
console.log('intercept: locked plot');

// insufficient resources
payload = structuredClone(base);
payload.balances = {...payload.balances, steel: 0};
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="2"]').click();
posts = [];
const bad = page.locator('.trial-plot-panel form button').last();
await bad.waitFor();
assert.ok(await bad.isDisabled());
await bad.evaluate(b => b.click());
assert.equal(posts.length, 0);
console.log('intercept: insufficient resources');

// missing research
payload = structuredClone(base);
payload.plots = payload.plots.map(p => p.number === 2 ? {
  ...p, quotes: p.quotes.map(q => q.building === 'heating_station' ? {...q, research_unlocked: false} : q),
} : p);
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="2"]').click();
await page.locator('.trial-plot-panel select').selectOption('heating_station');
const locked = page.locator('.trial-plot-panel form button').last();
assert.ok(await locked.isDisabled());
console.log('intercept: missing research');

// full queue
payload = structuredClone(base);
payload.construction_capacity = 1;
payload.jobs = [{id: 'j1', plot: 3, building: 'housing', target_level: 1, kind: 'build', status: 'active',
  started_us: base.clock.game_us, due_us: base.clock.game_us + 60e6, paused_reason: null, remaining_work_us: null}];
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="2"]').click();
assert.ok(await page.locator('.trial-plot-panel form button').last().isDisabled());
console.log('intercept: full queue');

// paused job badge + empty timer
payload = structuredClone(base);
payload.jobs = [{id: 'j2', plot: 0, building: 'generator', target_level: 2, kind: 'upgrade', status: 'active',
  started_us: base.clock.game_us, due_us: base.clock.game_us + 60e6, paused_reason: 'manual', remaining_work_us: null}];
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
await page.locator('[data-plot="0"]').click();
assert.match(await page.locator('.trial-plot-panel .timer').innerText(), /Paused|Wstrzymano/i);
console.log('intercept: paused');

// upgrade in progress level 0 art
payload = structuredClone(base);
payload.plots = payload.plots.map(p => p.number === 2 ? {...p, building: 'housing', level: 0} : p);
payload.jobs = [{id: 'j3', plot: 2, building: 'housing', target_level: 1, kind: 'build', status: 'active',
  started_us: base.clock.game_us, due_us: base.clock.game_us + 60e6, paused_reason: null, remaining_work_us: null}];
await page.reload();
await page.getByRole('button', {name: /UI-03A/}).click();
const lot=page.locator('[data-plot="2"]');
assert.equal(await lot.getAttribute('data-level'),'0');
assert.equal(await lot.getAttribute('data-under-work'),'true');
console.log('intercept: level-0 construction');

server.httpServer.close();
await browser.close();
console.log('intercept harness OK');