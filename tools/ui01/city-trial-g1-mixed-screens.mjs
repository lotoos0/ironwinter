// Mixed-label review shots + plot crops → /opt/cursor/artifacts
import {chromium} from 'playwright';
import {createHash} from 'node:crypto';
import {readFileSync, mkdirSync} from 'node:fs';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';

const out = '/opt/cursor/artifacts';
const crops = `${out}/crops`;
mkdirSync(crops, {recursive: true});
const nordSrc = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
const layout = JSON.parse(readFileSync('apps/web/src/city-trial/anchors.json', 'utf8'));
const twelveIds = ['generator', 'command_center', 'housing', 'barracks', 'coal_mine', 'iron_mine', 'warehouse',
  'greenhouse', 'guard_tower', 'oil_derrick', 'fortification', 'heating_station'];
const season = {phase: 'awakening', end_us: nordSrc.clock.game_us + 86400000000, successor_id: null, archived: false};

function job(overrides) {
  return {id: '11111111-1111-4111-8111-111111111111', plot: 2, building: 'housing', target_level: 1,
    kind: 'construction', status: 'active', started_us: nordSrc.clock.game_us, due_us: nordSrc.clock.game_us + 36000000000,
    paused_reason: null, remaining_work_us: null, cost: {steel: 150000, components: 5000}, ...overrides};
}

const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4194, strictPort: true},
});

async function mock(page, fixture, email, lang) {
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) return route.fulfill({json: {email, csrf: 'g1', role: 'player'}});
    if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
      return route.fulfill({json: [{id: fixture.world.id, name: fixture.world.name, joined: true, mode: fixture.world.mode, speed: fixture.world.speed}]});
    }
    if (path.endsWith('/city')) return route.fulfill({json: fixture});
    if (path.endsWith('/season')) return route.fulfill({json: season});
    return route.fulfill({json: []});
  });
  await page.goto('http://127.0.0.1:4194/', {waitUntil: 'domcontentloaded'});
  await page.locator('.language select').selectOption(lang);
  await page.evaluate(({id, em}) => localStorage.setItem('ironwinter-world:' + em, id), {id: fixture.world.id, em: email});
  await page.reload({waitUntil: 'domcontentloaded'});
}

function freeze() {
  const f = structuredClone(nordSrc);
  f.clock = {...f.clock, paused: true};
  return f;
}

function mixed() {
  const f = freeze();
  const gameUs = f.clock.game_us;
  f.plots = layout.plots.map((a, i) => ({
    number: a.number, ring: a.ring, building: twelveIds[i], level: 1, unlocked: true,
    quotes: [], condition: 1000, temperature_centi: -1400, workers: 3, repair_quote: null,
  }));
  f.plots[1] = {...f.plots[1], building: 'command_center', level: 1, condition: 600,
    repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000}};
  f.plots[5] = {...f.plots[5], building: 'coal_mine', level: 0};
  f.jobs = [
    job({plot: 3, building: 'barracks', target_level: 2, paused_reason: 'workforce', remaining_work_us: 12000000000}),
    job({plot: 5, building: 'coal_mine', target_level: 1}),
  ];
  return f;
}

async function openTrial(page) {
  await page.getByRole('button', {name: /UI-03A|Podgląd|City trial/i}).click();
  await page.locator('.trial-playable').first().waitFor({timeout: 60000});
  await page.evaluate(() => { const d = document.querySelector('.trial-diagnostics'); if (d) d.open = false; });
  await page.locator('.trial-board').waitFor({timeout: 30000});
}

async function cropPlots(page, prefix) {
  for (let p = 0; p <= 5; p++) {
    await page.locator(`[data-plot="${p}"]`).screenshot({path: `${crops}/${prefix}-plot${p}.png`});
  }
}

async function scroll390Mixed(page) {
  await page.evaluate(() => {
    const view = document.querySelector('.trial-viewport');
    const board = document.querySelector('.trial-board');
    const p2 = document.querySelector('[data-plot="2"]');
    const p4 = document.querySelector('[data-plot="4"]');
    if (!view || !board) return;
    const cx = (p2 && p4)
      ? (p2.getBoundingClientRect().left + p4.getBoundingClientRect().right) / 2
      : board.getBoundingClientRect().left + board.getBoundingClientRect().width / 2;
    const vx = view.getBoundingClientRect().left + view.clientWidth / 2;
    view.scrollLeft = Math.max(0, view.scrollLeft + (cx - vx));
    view.scrollTop = Math.max(0, board.getBoundingClientRect().height * 0.22);
  });
}

async function shot(browser, {name, width, height, lang = 'pl', dpr = 1, scroll390 = false}) {
  const fixture = mixed();
  const page = await browser.newPage({viewport: {width, height}, deviceScaleFactor: dpr});
  await mock(page, fixture, `${name}@g1.example.com`, lang);
  await openTrial(page);
  if (scroll390) await scroll390Mixed(page);
  await page.locator('.trial img').evaluateAll(nodes => Promise.all(nodes.map(img => img.decode().catch(() => {}))));
  assert.equal(await page.locator('.trial-lot img').count(), 12);
  const path = `${out}/${name}.png`;
  await page.screenshot({path, fullPage: true});
  await cropPlots(page, name);
  const sha = createHash('sha256').update(readFileSync(path)).digest('hex');
  await page.close();
  return {name, sha};
}

const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const hashes = [];
for (const row of [
  {name: 'g1-mixed-1672-pl', width: 1672, height: 941},
  {name: 'g1-mixed-1280-pl', width: 1280, height: 800},
  {name: 'g1-mixed-768-pl', width: 768, height: 1024},
  {name: 'g1-mixed-390-pl', width: 390, height: 844, dpr: 2, scroll390: true},
]) {
  hashes.push(await shot(browser, row));
}
await browser.close();
server.httpServer.close();
for (const row of hashes) console.log(row.name, row.sha);