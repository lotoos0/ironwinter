// UI-03H review shots → private store only.
import {chromium} from 'playwright';
import {mkdirSync, readFileSync, rmSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {openPlayableCity, startWebPreview} from './playable-city.mjs';
import {twelveOccupied, stashArt, restoreArt, webBuild, mockApi, bootCity} from './ui03h-checks.mjs';

const store = '/cursor/stores/store-ef267cd9-e4c8-4e9d-8f36-621b02259831/ironwinter-ui-03h-2026-12-24';
mkdirSync(store, {recursive: true});
rmSync(`${store}/classic-switch-1672-pl.png`, {force: true});

const build = spawnSync('pnpm', ['--dir', 'apps/web', 'build'], {stdio: 'inherit'});
if (build.status !== 0) process.exit(build.status ?? 1);

const nord = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
const base = structuredClone(nord);
base.clock = {...base.clock, paused: true};
const season = {phase: 'awakening', end_us: base.clock.game_us + 86400000000, successor_id: null, archived: false};
const payloadRef = {current: twelveOccupied(base), posts: [], constructionFail: 0, abortNextPost: false};

const server = await startWebPreview(4197, {proxy: false});
const browser = await chromium.launch();

async function shot(page, name) {
  await page.screenshot({path: `${store}/${name}.png`, fullPage: true});
}

let page = await browser.newPage({viewport: {width: 1672, height: 941}});
await mockApi(page, 'twelve@ui02.example.com', payloadRef, season);
await bootCity(page, 'twelve@ui02.example.com', base.world.id, 'pl', 4197);
await openPlayableCity(page, s => page.locator(s), 'twelve@ui02.example.com');
await shot(page, 'modern-twelve-1672-pl');
await page.close();

page = await browser.newPage({viewport: {width: 1672, height: 941}});
const classicRef = {current: base, posts: [], constructionFail: 0, abortNextPost: false};
await mockApi(page, 'classic@ui02.example.com', classicRef, season);
await page.goto('http://127.0.0.1:4197/');
await page.locator('.language select').selectOption('pl');
await page.evaluate(({id, em}) => {
  localStorage.setItem('ironwinter-world:' + em, id);
  localStorage.setItem('ironwinter-city-view:' + em, 'classic');
}, {id: base.world.id, em: 'classic@ui02.example.com'});
await page.reload();
await page.locator('.plot-grid').waitFor();
await shot(page, 'classic-1672-pl');
await page.close();

let blockChunk = true;
page = await browser.newPage({viewport: {width: 1672, height: 941}});
const fallbackRef = {current: base, posts: [], constructionFail: 0, abortNextPost: false};
await mockApi(page, 'fallback@ui02.example.com', fallbackRef, season);
await page.route('**/assets/Trial-*.js', route => {
  if (blockChunk) return route.abort('failed');
  return route.continue();
});
await bootCity(page, 'fallback@ui02.example.com', base.world.id, 'pl', 4197);
await page.reload();
await page.locator('.plot-grid').waitFor({timeout: 20000});
await shot(page, 'fallback-notice-1672-pl');
await page.close();

await server.httpServer.close();

stashArt();
webBuild();
const noArtServer = await startWebPreview(4198, {proxy: false});
for (const [w, h, name] of [[1672, 941, 'no-art-1672-pl'], [390, 844, 'no-art-390-pl']]) {
  const p = await browser.newPage({viewport: {width: w, height: h}});
  const playable = structuredClone(base);
  playable.plots = playable.plots.map(p => ({
    ...p, unlocked: true, building: p.number >= 2 ? null : p.building, level: p.number >= 2 ? 0 : p.level,
    quotes: p.number === 2 ? [{building: 'housing', target_level: 1, cost: {steel: 150000, components: 5000},
      duration_us: 60000000, research_requirement: null, research_unlocked: true}] : (p.quotes || []),
  }));
  const ref = {current: playable, posts: [], constructionFail: 0, abortNextPost: false};
  await mockApi(p, `noart-${name}@x`, ref, season);
  await bootCity(p, `noart-${name}@x`, base.world.id, 'pl', 4198);
  await openPlayableCity(p, s => p.locator(s), `noart-${name}@x`);
  await shot(p, name);
  await p.close();
}
page = await browser.newPage({viewport: {width: 1672, height: 941}});
const panelFixture = structuredClone(base);
panelFixture.plots = panelFixture.plots.map(p => p.number === 2 ? {...p, building: null, level: 0, unlocked: true,
  quotes: [{building: 'housing', target_level: 1, cost: {steel: 150000, components: 5000},
    duration_us: 60000000, research_requirement: null, research_unlocked: true}]} : p);
const panelRef = {current: panelFixture, posts: [], constructionFail: 0, abortNextPost: false};
await mockApi(page, 'panel@x', panelRef, season);
await bootCity(page, 'panel@x', base.world.id, 'pl', 4198);
await openPlayableCity(page, s => page.locator(s), 'panel@x');
await page.locator('[data-plot="2"] .trial-pin').click({force: true});
await page.locator('.trial-plot-panel').waitFor();
await shot(page, 'no-art-build-panel-1672-pl');
await page.close();

await noArtServer.httpServer.close();
restoreArt();
webBuild();

await browser.close();
console.log('screens saved to', store);