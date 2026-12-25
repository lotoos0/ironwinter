// UI-03H checks on the normal web build (intercepted unless noted).
import {chromium} from 'playwright';
import {readFileSync, readdirSync} from 'node:fs';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import assert from 'node:assert/strict';
import {openPlayableCity, startWebPreview, switchToClassicCity} from './playable-city.mjs';
import {runUi03hChecks} from './ui03h-checks.mjs';

const build = spawnSync('pnpm', ['--dir', 'apps/web', 'build'], {stdio: 'inherit'});
if (build.status !== 0) process.exit(build.status ?? 1);

const base = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
base.clock = {...base.clock, paused: true};
const season = {phase: 'awakening', end_us: base.clock.game_us + 86400000000, successor_id: null, archived: false};

const diagNeedles = ['trial-diagnostics', 'TrialDiagnostics', 'name=study', 'name=baseline'];
for (const file of readdirSync('apps/web/dist/assets')) {
  if (!file.endsWith('.js')) continue;
  const text = readFileSync(join('apps/web/dist/assets', file), 'utf8');
  for (const needle of diagNeedles) {
    assert.ok(!text.includes(needle), `production bundle contains diagnostics marker ${needle}: ${file}`);
  }
}

const server = await startWebPreview(4190, {proxy: false});
const browser = await chromium.launch();
const page = await browser.newPage({viewport: {width: 1672, height: 941}});
const loc = sel => page.locator(sel);
await page.route('**/api/v1/**', route => {
  const path = new URL(route.request().url()).pathname;
  if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) {
    return route.fulfill({json: {email: 'h03a@ui02.example.com', csrf: 'h03', role: 'player'}});
  }
  if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
    return route.fulfill({json: [{id: base.world.id, name: base.world.name, joined: true, mode: 'public', speed: 5}]});
  }
  if (path.endsWith('/city')) return route.fulfill({json: base});
  if (path.endsWith('/season')) return route.fulfill({json: season});
  return route.fulfill({json: []});
});

await page.goto('http://127.0.0.1:4190/');
await page.evaluate(({id}) => localStorage.setItem('ironwinter-world:h03a@ui02.example.com', id), {id: base.world.id});
await page.reload();
await openPlayableCity(page, loc, 'h03a@ui02.example.com');
assert.ok(await loc('.trial-playable').isVisible(), 'default modern city (intercepted)');
console.log('intercept: default modern city view');

await switchToClassicCity(page, loc);
await page.getByRole('button', {name: /New city view|Nowy widok/i}).click();
await loc('.trial-playable').waitFor();
console.log('intercept: classic and modern view toggle');

const pageB = await browser.newPage();
await pageB.route('**/api/v1/**', route => {
  const path = new URL(route.request().url()).pathname;
  if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) {
    return route.fulfill({json: {email: 'h03b@ui02.example.com', csrf: 'h03', role: 'player'}});
  }
  if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
    return route.fulfill({json: [{id: base.world.id, name: base.world.name, joined: true, mode: 'public', speed: 5}]});
  }
  if (path.endsWith('/city')) return route.fulfill({json: base});
  if (path.endsWith('/season')) return route.fulfill({json: season});
  return route.fulfill({json: []});
});
await pageB.goto('http://127.0.0.1:4190/');
await pageB.evaluate(({id}) => {
  localStorage.setItem('ironwinter-world:h03b@ui02.example.com', id);
  localStorage.setItem('ironwinter-city-view:h03b@ui02.example.com', 'classic');
}, {id: base.world.id});
await pageB.reload();
await pageB.locator('.plot-grid').waitFor();
await pageB.close();
console.log('intercept: two accounts same context classic vs modern preference');

await page.evaluate(() => localStorage.setItem('ironwinter-city-view:h03a@ui02.example.com', '{not-json'));
await page.reload();
await openPlayableCity(page, loc, 'h03a@ui02.example.com');
assert.ok(await loc('.trial-playable').isVisible(), 'corrupt preference falls back to modern');
console.log('intercept: corrupt preference falls back to modern');

await browser.close();
await server.httpServer.close();

await runUi03hChecks({base, season});
console.log('city-h03 harness OK');