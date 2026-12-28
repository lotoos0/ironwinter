// Verify terrain diagnostics ship only in the city-trial build output.
import {chromium} from 'playwright';
import {existsSync, readFileSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';

const base = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
base.clock = {...base.clock, paused: true};

if (!existsSync('output/ui-03a-dist/index.html')) {
  const r = spawnSync('pnpm', ['--dir', 'apps/web', 'build:city-trial'], {stdio: 'inherit'});
  if (r.status !== 0) process.exit(r.status ?? 1);
}
const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4192, strictPort: true},
});
const browser = await chromium.launch();
const page = await browser.newPage();
await page.route('**/api/v1/**', route => {
  const path = new URL(route.request().url()).pathname;
  if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) {
    return route.fulfill({json: {email: 'diag@ui02.example.com', csrf: 'd', role: 'player'}});
  }
  if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
    return route.fulfill({json: [{id: base.world.id, name: base.world.name, joined: true, mode: 'public', speed: 5}]});
  }
  if (path.endsWith('/city')) return route.fulfill({json: base});
  if (path.endsWith('/season')) return route.fulfill({json: {phase: 'awakening', end_us: base.clock.game_us + 1, successor_id: null, archived: false}});
  return route.fulfill({json: []});
});
await page.goto('http://127.0.0.1:4192/');
await page.evaluate(({id, em}) => localStorage.setItem('ironwinter-world:' + em, id), {id: base.world.id, em: 'diag@ui02.example.com'});
await page.reload();
await page.locator('.trial-playable').waitFor({timeout: 60000});
await page.locator('.trial-diagnostics').waitFor();
assert.equal(await page.locator('.trial-diagnostics summary').count(), 1);
await browser.close();
await server.httpServer.close();
console.log('city-trial diagnostics harness OK');