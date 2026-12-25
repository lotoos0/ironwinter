// UI-03G review screenshots (store only, diagnostics collapsed unless noted).
import {chromium, firefox} from 'playwright';
import {createRequire} from 'node:module';
import {mkdirSync, readFileSync, rmSync, cpSync, readdirSync} from 'node:fs';
import {randomBytes} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {syncArtPack} from './sync-art-pack.mjs';

const store = process.env.UI03G_SCREEN_STORE || '/cursor/stores/bot/ironwinter-ui-03g-2026-12-23';
mkdirSync(store, {recursive: true});
const superseded = [
  'old-screen-after.png', '1672-pl-plot-panel-steelworks.png', 'empty-plot-1280.png', 'locked-plot-1280.png',
  '1280-en-playable.png', '390-pl-playable.png', '768-pl-playable.png', '1672-pl-art-study-before-style.png',
  '1672-pl-board-batch2.png', '1672-pl-playable-live.png', 'build-panel-empty.png', 'no-artwork-fallback.png',
  '1280-en.png', '1280-en-panel.png', '390-board.png', '390-board-panel.png', '768-board.png', '768-board-panel.png',
  'classic-after-1672.png',
];
for (const f of superseded) {
  try { rmSync(store + '/' + f); } catch { /* absent */ }
}
const baseRoot = process.env.IW_CLASSIC_BASE || '/tmp/iw-ui03g-base';
const nordSrc = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
const layout = JSON.parse(readFileSync('apps/web/src/city-trial/anchors.json', 'utf8'));
const twelveIds = ['generator', 'command_center', 'housing', 'barracks', 'coal_mine', 'iron_mine', 'warehouse',
  'greenhouse', 'guard_tower', 'oil_derrick', 'fortification', 'heating_station'];
const season = phase => ({phase: 'awakening', end_us: nordSrc.clock.game_us + 86400000000, successor_id: null, archived: false});
syncArtPack(baseRoot);
if (spawnSync('pnpm', ['--dir', 'apps/web', 'build:city-trial'], {cwd: baseRoot, stdio: 'inherit'}).status !== 0) process.exit(1);
if (spawnSync('pnpm', ['--dir', 'apps/web', 'build:city-trial'], {stdio: 'inherit'}).status !== 0) process.exit(1);

const vite = createRequire(import.meta.url)('../../apps/web/node_modules/vite');
const liveServer = await vite.preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4188, strictPort: true,
    proxy: {'/api': {target: 'http://127.0.0.1:8193', ws: true}}},
});
const baseServer = await createRequire(import.meta.url)(baseRoot + '/apps/web/node_modules/vite').preview({
  configFile: false, root: baseRoot + '/output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4196, strictPort: true},
});
const interceptServer = await vite.preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4191, strictPort: true},
});
const collapse = async page => page.evaluate(() => { const d = document.querySelector('.trial-diagnostics'); if (d) d.open = false; });
const decode = async page => page.locator('.trial img').evaluateAll(nodes => Promise.all(nodes.map(img => img.decode().catch(() => {}))));
async function shot(page, name) { await decode(page); await page.screenshot({path: store + '/' + name + '.png', fullPage: true}); }

function job(overrides) {
  return {id: '11111111-1111-4111-8111-111111111111', plot: 2, building: 'housing', target_level: 1,
    kind: 'construction', status: 'active', started_us: nordSrc.clock.game_us, due_us: nordSrc.clock.game_us + 36000000000,
    paused_reason: null, remaining_work_us: null, cost: {steel: 150000, components: 5000}, ...overrides};
}

async function mockShell(page, port, fixture, email = 'shots@ui02.example.com') {
  const identity = {email, csrf: 'z', role: 'player'};
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) return route.fulfill({json: identity});
    if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
      return route.fulfill({json: [{id: fixture.world.id, name: fixture.world.name, joined: true, mode: fixture.world.mode, speed: fixture.world.speed}]});
    }
    if (path.endsWith('/city')) return route.fulfill({json: fixture});
    if (path.endsWith('/season')) return route.fulfill({json: season()});
    if (path.includes('/ledger')) return route.fulfill({json: [{delta: {steel: -1000}, reason: 'construction', at_us: fixture.clock.game_us}]});
    if (path.includes('/quests') || path.includes('/standings')) return route.fulfill({json: []});
    return route.fulfill({json: []});
  });
  await page.goto(`http://127.0.0.1:${port}/`, {waitUntil: 'domcontentloaded'});
  await page.evaluate(({id, em}) => localStorage.setItem('ironwinter-world:' + em, id), {id: fixture.world.id, em: email});
  await page.reload({waitUntil: 'domcontentloaded'});
}

async function openTrial(page, ready = '.trial-playable') {
  const entry = page.getByRole('button', {name: /UI-03A|Podgląd miasta|City trial/i});
  await entry.waitFor({timeout: 60000});
  await entry.click();
  await page.locator(ready).first().waitFor({timeout: 60000});
  await collapse(page);
}

async function registerLogin(page, lang, player, password) {
  await page.locator('.language select').selectOption(lang);
  await page.locator('[name=email]').fill(player);
  await page.locator('[name=password]').fill(password);
  await page.locator('[value=register]').click();
  await page.waitForResponse(r => r.url().endsWith('/auth/register'), {timeout: 15000});
  await page.locator('[value=login]').click();
  await page.locator('.world-card').first().waitFor();
}

async function joinCity(page, world, name) {
  if (await page.getByRole('button', {name: /worlds|serwery/i}).isVisible()) {
    await page.getByRole('button', {name: /worlds|serwery/i}).click();
  }
  const wait = page.waitForResponse(async r => r.url().endsWith('/city') && r.status() === 200);
  await page.locator('.world-card').filter({hasText: world}).locator('button').click();
  if (await page.locator('.join-panel input').isVisible().catch(() => false)) {
    await page.locator('.join-panel input').fill(name);
    await page.locator('.join-panel [type=submit]').click();
  }
  return (await wait).json();
}

// --- UI-03F trial before (base b64d3d1 + art pack) and classic before ---
const beforeFixture = structuredClone(nordSrc);
beforeFixture.clock = {...beforeFixture.clock, paused: true};
const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
{
  const page = await browser.newPage({viewport: {width: 1672, height: 941}});
  await mockShell(page, 4196, beforeFixture, 'classic-before@ui02.example.com');
  await page.locator('.plot-grid').waitFor({timeout: 60000});
  const beforeHeight = await page.evaluate(() => document.documentElement.scrollHeight);
  await shot(page, 'classic-before-1672-pl');
  console.log('classic-before fullPage height', beforeHeight);
}
{
  const page = await browser.newPage({viewport: {width: 1672, height: 941}});
  await mockShell(page, 4188, beforeFixture, 'classic-after@ui02.example.com');
  await page.locator('.plot-grid').waitFor({timeout: 60000});
  const afterHeight = await page.evaluate(() => document.documentElement.scrollHeight);
  await shot(page, 'classic-after-1672-pl');
  console.log('classic-after fullPage height', afterHeight);
  await openTrial(page, '.trial-board, section.trial');
  await shot(page, 'before-ui03f-1672');
}
await browser.close();

// --- Intercepted fixture states ---
const interceptCases = [
  ['intercepted-level0-construction', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    f.plots = f.plots.map(p => p.number === 2 ? {...p, building: 'housing', level: 0} : p);
    f.jobs = [job({plot: 2, building: 'housing', target_level: 1})];
    return f;
  }],
  ['intercepted-upgrade-progress', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    f.jobs = [job({plot: 1, building: 'command_center', target_level: 2})];
    return f;
  }],
  ['intercepted-damaged-repair', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    f.plots = f.plots.map(p => p.number === 1 ? {...p, condition: 600,
      repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000}} : p);
    f.jobs = [];
    return f;
  }],
  ['intercepted-paused-workforce', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    f.plots = f.plots.map(p => p.number === 4 ? {...p, building: 'coal_mine', level: 1, workers: 2} : p);
    f.jobs = [job({plot: 4, building: 'coal_mine', target_level: 2, paused_reason: 'workforce', remaining_work_us: 12000000000})];
    return f;
  }],
  ['intercepted-full-queue-jump', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true}; f.construction_capacity = 2;
    f.jobs = [job({plot: 2, id: '22222222-2222-4222-8222-222222222222'}),
      job({plot: 3, id: '33333333-3333-4333-8333-333333333333', building: 'barracks'})];
    return f;
  }],
  ['intercepted-insufficient-resources', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true}; f.balances = {...f.balances, steel: 0};
    return f;
  }],
  ['intercepted-locked-plot', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    f.plots = f.plots.map(p => p.number === 11 ? {...p, unlocked: false, quotes: []} : p);
    return f;
  }],
  ['intercepted-ledger-open', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    return f;
  }],
  ['intercepted-quests-open', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    return f;
  }],
  ['intercepted-twelve-occupied', () => {
    const f = structuredClone(nordSrc); f.clock = {...f.clock, paused: true};
    f.plots = layout.plots.map((a, i) => ({
      number: a.number, ring: a.ring, building: twelveIds[i], level: 1, unlocked: true,
      quotes: [], condition: 1000, temperature_centi: -1400, workers: 3, repair_quote: null,
    }));
    f.jobs = [];
    return f;
  }],
];
const ib = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
for (const [name, builder] of interceptCases) {
  const page = await ib.newPage({viewport: {width: 1672, height: 941}});
  await mockShell(page, 4191, builder(), name + '@x.com');
  await openTrial(page);
  const plot = name.includes('locked') ? 11 : name.includes('paused') ? 4 : name.includes('damaged') ? 1 : 2;
  if (!name.includes('ledger') && !name.includes('quests')) {
    await page.locator(`[data-plot="${plot}"] .trial-pin`).click({force: true, timeout: 15000});
  }
  if (name.includes('ledger')) {
    await page.getByRole('tab', {name: /ledger|rejestr/i}).click({timeout: 15000});
  }
  if (name.includes('quests')) {
    await page.getByRole('tab', {name: /quest|zadani/i}).click({timeout: 15000});
  }
  await shot(page, name);
  await page.close();
}
await ib.close();

// --- Live API states ---
const password = randomBytes(16).toString('hex');
const live = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const page = await live.newPage({viewport: {width: 1672, height: 941}});
await page.goto('http://127.0.0.1:4188/', {waitUntil: 'domcontentloaded'});
const player = 'shots' + Date.now() + '@ui03.example.com';
await registerLogin(page, 'pl', player, password);
const nord = await joinCity(page, 'Nordhafen', 'Shots Nord');
await openTrial(page);
await shot(page, 'after-1672-pl');
const empty = nord.plots.find(p => p.unlocked && !p.building);
await page.locator(`[data-plot="${empty.number}"] .trial-pin`).click({force: true});
const buildBtn = page.locator('.trial-plot-panel form button').last();
if (await buildBtn.isEnabled()) {
  await buildBtn.click();
  await page.waitForResponse(r => r.url().includes('/city/construction'), {timeout: 30000});
}
await shot(page, 'live-level0-construction');
const finished = nord.plots.find(p => p.building === 'housing' && (p.level ?? 0) > 0);
if (finished) {
  await page.locator(`[data-plot="${finished.number}"] .trial-pin`).click({force: true});
  await shot(page, 'live-level0-vs-finished-selected');
  await page.locator(`[data-plot="${empty.number}"] .trial-pin`).click({force: true});
  await shot(page, 'live-level0-vs-finished-level0-selected');
}
const cc = nord.plots.find(p => p.building === 'command_center');
await page.locator(`[data-plot="${cc.number}"] .trial-pin`).click({force: true});
const upgrade = page.locator('.trial-plot-panel form button').last();
if (await upgrade.isEnabled()) {
  await upgrade.click();
  await page.waitForResponse(r => r.url().includes('/city/construction'), {timeout: 30000});
}
await shot(page, 'live-upgrade-in-progress');
await page.getByRole('button', {name: /back|klasycz/i}).click();
await page.locator('.plot-grid').waitFor({timeout: 30000});
await page.getByRole('button', {name: /worlds|serwery/i}).click();
const polaris = await joinCity(page, 'Polaris', 'Shots Polar');
await openTrial(page);
await page.locator('.trial-panel-tabs button').first().click();
await page.locator('.survival').waitFor();
await shot(page, 'live-heating-open');
await live.close();

for (const [engine, width, height, lang, tag] of [
  [chromium, 1280, 800, 'en', 'after-1280-en'],
  [chromium, 768, 1024, 'pl', 'after-768-pl'],
  [firefox, 390, 844, 'en', 'after-390-en'],
]) {
  const b = await engine.launch(engine === chromium ? {channel: 'msedge', args: ['--no-proxy-server']} : {});
  const p = await b.newPage({viewport: {width, height}});
  const ep = 'vp' + Date.now() + tag + '@ui03.example.com';
  await p.goto('http://127.0.0.1:4188/');
  await registerLogin(p, lang, ep, password);
  await joinCity(p, 'Nordhafen', 'Shot ' + tag);
  await openTrial(p);
  await p.screenshot({path: store + '/' + tag + '.png', fullPage: true});
  await b.close();
}

liveServer.httpServer.close();
baseServer.httpServer.close();
interceptServer.httpServer.close();
console.log('screens saved:', readdirSync(store).sort().join(', '));