// UI-03H review shots → private store only.
import {chromium} from 'playwright';
import {mkdirSync} from 'node:fs';
import {readFileSync} from 'node:fs';
import {openPlayableCity, startWebPreview, switchToClassicCity} from './playable-city.mjs';

const store = '/cursor/stores/store-ef267cd9-e4c8-4e9d-8f36-621b02259831/ironwinter-ui-03h-2026-12-24';
mkdirSync(store, {recursive: true});
const base = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
base.clock = {...base.clock, paused: true};
const season = {phase: 'awakening', end_us: base.clock.game_us + 86400000000, successor_id: null, archived: false};

const server = await startWebPreview(4197, {proxy: false});
const browser = await chromium.launch();
async function mock(page, email) {
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) return route.fulfill({json: {email, csrf: 's', role: 'player'}});
    if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
      return route.fulfill({json: [{id: base.world.id, name: base.world.name, joined: true, mode: 'public', speed: 5}]});
    }
    if (path.endsWith('/city')) return route.fulfill({json: base});
    if (path.endsWith('/season')) return route.fulfill({json: season});
    return route.fulfill({json: []});
  });
}
for (const [w, h, name] of [[1672, 941, 'modern-1672-pl'], [1280, 800, 'modern-1280-pl'], [768, 1024, 'modern-768-pl'], [390, 844, 'modern-390-pl']]) {
  const page = await browser.newPage({viewport: {width: w, height: h}});
  await mock(page, 'shot@ui02.example.com');
  await page.goto('http://127.0.0.1:4197/');
  await page.locator('.language select').selectOption('pl');
  await page.evaluate(({id, em}) => localStorage.setItem('ironwinter-world:' + em, id), {id: base.world.id, em: 'shot@ui02.example.com'});
  await page.reload();
  await openPlayableCity(page, s => page.locator(s));
  await page.screenshot({path: `${store}/${name}.png`, fullPage: true});
  await page.close();
}
let page = await browser.newPage({viewport: {width: 1672, height: 941}});
await mock(page, 'classic@ui02.example.com');
await page.goto('http://127.0.0.1:4197/');
await page.evaluate(({id, em}) => {
  localStorage.setItem('ironwinter-world:' + em, id);
  localStorage.setItem('ironwinter-city-view:' + em, 'classic');
}, {id: base.world.id, em: 'classic@ui02.example.com'});
await page.reload();
await page.locator('.plot-grid').waitFor();
await page.screenshot({path: `${store}/classic-1672-pl.png`, fullPage: true});
page = await browser.newPage({viewport: {width: 1672, height: 941}});
await mock(page, 'switch@ui02.example.com');
await page.goto('http://127.0.0.1:4197/');
await page.evaluate(({id, em}) => localStorage.setItem('ironwinter-world:' + em, id), {id: base.world.id, em: 'switch@ui02.example.com'});
await page.reload();
await openPlayableCity(page, s => page.locator(s));
await switchToClassicCity(page, s => page.locator(s));
await page.screenshot({path: `${store}/classic-switch-1672-pl.png`, fullPage: true});
await browser.close();
await server.httpServer.close();
console.log('screens saved to', store);