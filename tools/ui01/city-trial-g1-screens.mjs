// UI-03G.1 review screenshots → /opt/cursor/artifacts (not in git).
import {chromium} from 'playwright';
import {createHash} from 'node:crypto';
import {readFileSync, mkdirSync} from 'node:fs';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';

const out = '/opt/cursor/artifacts';
mkdirSync(out, {recursive: true});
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
    const identity = {email, csrf: 'g1', role: 'player'};
    if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) return route.fulfill({json: identity});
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

async function openTrial(page) {
  await page.getByRole('button', {name: /UI-03A|Podgląd|City trial/i}).click();
  await page.locator('.trial-playable').first().waitFor({timeout: 60000});
  await page.evaluate(() => { const d = document.querySelector('.trial-diagnostics'); if (d) d.open = false; });
  await page.locator('.trial-board').waitFor({timeout: 30000});
}

function freeze() {
  const f = structuredClone(nordSrc);
  f.clock = {...f.clock, paused: true};
  return f;
}

function twelve() {
  const f = freeze();
  f.plots = layout.plots.map((a, i) => ({
    number: a.number, ring: a.ring, building: twelveIds[i], level: 1, unlocked: true,
    quotes: [], condition: 1000, temperature_centi: -1400, workers: 3, repair_quote: null,
  }));
  f.jobs = [];
  return f;
}

function mixed() {
  const f = twelve();
  const gameUs = f.clock.game_us;
  f.plots = f.plots.map(p => {
    if (p.number === 1) return {...p, building: 'command_center', level: 1, condition: 600,
      repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000}};
    if (p.number === 5) return {...p, building: 'coal_mine', level: 0};
    return p;
  });
  f.jobs = [
    job({plot: 3, building: 'barracks', target_level: 2, paused_reason: 'workforce', remaining_work_us: 12000000000}),
    job({plot: 5, building: 'coal_mine', target_level: 1}),
  ];
  return f;
}

async function selectPlot(page, plotNum) {
  await page.locator(`[data-plot="${plotNum}"]`).focus();
  await page.keyboard.press('Enter');
  await page.locator(`[data-plot="${plotNum}"][aria-pressed="true"]`).waitFor();
}

async function assertTwelveSprites(page) {
  await page.locator('.trial-lot img').evaluateAll(nodes => Promise.all(nodes.map(img => img.decode().catch(() => {}))));
  assert.equal(await page.locator('.trial-lot img').count(), 12);
}

async function assertEmptyBuildPanel(page, lang) {
  const h2 = await page.locator('.trial-plot-panel h2').innerText();
  assert(/wolna|empty|pusta/i.test(h2), `expected empty plot heading, got ${h2}`);
  assert(await page.locator('.trial-plot-panel select').isVisible());
  assert(await page.locator('.trial-cost-list').count() >= 1);
  assert(await page.locator('.trial-plot-panel form button').isVisible());
}

async function assertUpgradePanel(page) {
  const h2 = await page.locator('.trial-plot-panel h2').innerText();
  assert(/centrum dowodzenia|command center/i.test(h2));
  assert(await page.locator('.trial-cost-list').count() >= 1);
  const btn = page.locator('.trial-plot-panel form button').filter({hasText: /rozbudow|upgrade/i});
  assert(await btn.count() >= 1);
}

async function assertRepairPanel(page, lang) {
  const h2 = await page.locator('.trial-plot-panel h2').innerText();
  assert(/centrum dowodzenia|command center/i.test(h2), `repair shot must show command center, got ${h2}`);
  assert(await page.locator('.repair-form').isVisible());
  assert(await page.locator('.trial-cost-list').count() >= 1, 'repair costs with icons');
  if (lang === 'pl') assert.match(await page.locator('.repair-form').innerText(), /napraw|repair/i);
}

async function assertLockedPanel(page, lang) {
  const h2 = await page.locator('.trial-plot-panel h2').innerText();
  assert(/zablokowana|locked/i.test(h2), `locked heading expected, got ${h2}`);
}

async function shot(browser, {name, width, height, lang, fixture, plot, select, assertPanel, dpr = 1}) {
  const page = await browser.newPage({viewport: {width, height}, deviceScaleFactor: dpr});
  await mock(page, fixture, `${name}@g1.example.com`, lang);
  await openTrial(page);
  if (plot != null) await selectPlot(page, plot);
  if (assertPanel) await assertPanel(page, lang);
  await page.locator('.trial img').evaluateAll(nodes => Promise.all(nodes.map(img => img.decode().catch(() => {}))));
  const path = `${out}/${name}.png`;
  await page.screenshot({path, fullPage: true});
  const sha = createHash('sha256').update(readFileSync(path)).digest('hex');
  await page.close();
  return {name, sha, bytes: readFileSync(path).length};
}

const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const empty = freeze().plots.find(p => p.unlocked && !p.building);
const damaged = freeze();
damaged.plots = damaged.plots.map(p => p.number === 1 ? {...p, building: 'command_center', level: 1, condition: 600,
  repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000}} : p);
const upgrade = freeze();
upgrade.plots = upgrade.plots.map(p => p.number === 1 ? {...p, building: 'command_center', level: 1,
  quotes: [{building: 'command_center', target_level: 2, cost: {steel: 50000, components: 2000},
    duration_us: 60000000000, research_unlocked: true}]} : p);
upgrade.jobs = [];
const locked = freeze();
locked.plots = locked.plots.map(p => p.number === 11 ? {...p, unlocked: false, quotes: []} : p);

const hashes = [];
for (const row of [
  {name: 'g1-twelve-1672-pl', width: 1672, height: 941, lang: 'pl', fixture: twelve(), assertPanel: assertTwelveSprites},
  {name: 'g1-twelve-1280-pl', width: 1280, height: 800, lang: 'pl', fixture: twelve(), assertPanel: assertTwelveSprites},
  {name: 'g1-mixed-1672-pl', width: 1672, height: 941, lang: 'pl', fixture: mixed(), assertPanel: assertTwelveSprites},
  {name: 'g1-mixed-1280-pl', width: 1280, height: 800, lang: 'pl', fixture: mixed(), assertPanel: assertTwelveSprites},
  {name: 'g1-mixed-768-pl', width: 768, height: 1024, lang: 'pl', fixture: mixed(), assertPanel: assertTwelveSprites},
  {name: 'g1-upgrade-1672-pl', width: 1672, height: 941, lang: 'pl', fixture: upgrade, plot: 1, assertPanel: assertUpgradePanel},
  {name: 'g1-damaged-repair-1672-pl', width: 1672, height: 941, lang: 'pl', fixture: damaged, plot: 1, assertPanel: assertRepairPanel},
  {name: 'g1-empty-build-1280-pl', width: 1280, height: 800, lang: 'pl', fixture: freeze(), plot: empty?.number, assertPanel: assertEmptyBuildPanel},
  {name: 'g1-locked-1672-pl', width: 1672, height: 941, lang: 'pl', fixture: locked, plot: 11, assertPanel: assertLockedPanel},
  {name: 'g1-768-pl', width: 768, height: 1024, lang: 'pl', fixture: twelve(), assertPanel: assertTwelveSprites},
  {name: 'g1-1280-en', width: 1280, height: 800, lang: 'en', fixture: twelve(), assertPanel: assertTwelveSprites},
  {name: 'g1-390-en', width: 390, height: 844, lang: 'en', fixture: freeze(), dpr: 2},
]) {
  hashes.push(await shot(browser, row));
}
await browser.close();
server.httpServer.close();
for (const row of hashes) console.log(row.name, row.sha);
const dups = hashes.map(h => h.sha).filter((s, i, a) => a.indexOf(s) !== i);
if (dups.length) {
  console.error('duplicate screenshot hashes', [...new Set(dups)]);
  process.exit(1);
}
console.log(JSON.stringify({hashes}, null, 2));