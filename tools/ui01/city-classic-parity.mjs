// Compare classic city DOM between base b64d3d1 and current builds (fixed fixture + clock).
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync, mkdirSync, existsSync} from 'node:fs';
import {chromium} from 'playwright';
import {createRequire} from 'node:module';
import {spawnSync} from 'node:child_process';

const baseRoot = process.env.IW_CLASSIC_BASE || '/tmp/iw-ui03g-base';
const nord = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
const winter = structuredClone(nord);
winter.survival = undefined;
winter.world = {...winter.world, name: 'Winterhold', mode: 'foundation'};
winter.name = 'Parity Winter';
const season = {phase: 'awakening', end_us: (nord.clock?.game_us ?? 0) + 86400000000, successor_id: null, archived: false};
const out = 'output/playwright/ui-03g/parity';
mkdirSync(out, {recursive: true});
const email = 'parity@ui02.example.com';
const identity = {email, csrf: 'parity', role: 'player'};

function build(root) {
  spawnSync('pnpm', ['--dir', 'apps/web', 'build:city-trial'], {cwd: root, stdio: 'inherit'});
}
if (!existsSync(baseRoot + '/output/ui-03a-dist/index.html')) build(baseRoot);
build(process.cwd());

async function preview(root, port) {
  return createRequire(import.meta.url)(root + '/apps/web/node_modules/vite').preview({
    configFile: false, root: root + '/output', build: {outDir: 'ui-03a-dist'},
    preview: {host: '127.0.0.1', port, strictPort: true},
  });
}

function mockRoutes(page, fixture) {
  const worldId = fixture.world.id;
  return page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) return route.fulfill({json: identity});
    if (path.endsWith('/auth/register')) return route.fulfill({status: 202, json: {status: 'registration_received'}});
    if (path.endsWith('/auth/logout')) return route.fulfill({json: {status: 'ok'}});
    if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
      return route.fulfill({json: [{id: worldId, name: fixture.world.name, joined: true, mode: fixture.world.mode, speed: fixture.world.speed}]});
    }
    if (path.endsWith('/city')) return route.fulfill({json: fixture});
    if (path.endsWith('/season')) return route.fulfill({json: season});
    if (path.includes('/quests')) return route.fulfill({json: []});
    if (path.includes('/standings')) return route.fulfill({json: []});
    if (path.includes('/ledger')) return route.fulfill({json: []});
    if (path.includes('/factions')) return route.fulfill({json: {}});
    return route.fulfill({status: 404, json: {detail: 'not_mocked', path}});
  });
}

async function cityScreenDigest(page) {
  return page.evaluate(() => {
    const grid = document.querySelector('.plot-grid');
    if (!grid) return null;
    const ws = grid.closest('.workspace');
    if (!ws) return null;
    const clone = ws.cloneNode(true);
    clone.querySelectorAll('button').forEach(b => { if (/UI-03A/.test(b.textContent || '')) b.remove(); });
    clone.querySelector('.command-feedback')?.replaceChildren();
    return clone.innerHTML.replace(/\s+/g, ' ').trim();
  });
}

async function capture(port, fixture, lang, tag, label) {
  const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
  const page = await browser.newPage({viewport: {width: 1672, height: 941}});
  await mockRoutes(page, fixture);
  await page.goto('http://127.0.0.1:' + port + '/');
  await page.locator('.language select').selectOption(lang);
  await page.evaluate(({id, em}) => localStorage.setItem('ironwinter-world:' + em, id), {id: fixture.world.id, em: email});
  await page.reload();
  await page.locator('.plot-grid').waitFor({timeout: 45000});
  if (tag === 'ledger') {
    await page.locator('section.panel button').filter({hasText: /Resource ledger|Księga surowców/i}).click();
    await page.locator('section.panel h2').filter({hasText: /Resource ledger|Księga surowców/i}).waitFor();
  }
  const html = await cityScreenDigest(page);
  const hash = createHash('sha256').update(html || '').digest('hex');
  await page.screenshot({path: out + '/' + label + '-' + lang + '-' + tag + '.png', fullPage: true});
  await browser.close();
  return hash;
}

const sBase = await preview(baseRoot, 4288);
const sNow = await preview(process.cwd(), 4289);
const variants = [
  {fixture: nord, tag: 'survival'},
  {fixture: winter, tag: 'foundation'},
  {fixture: {...structuredClone(nord), jobs: [{
    id: 'job-fixture', plot: 2, building: 'housing', target_level: 1, kind: 'build',
    status: 'active', started_us: nord.clock.game_us, due_us: nord.clock.game_us + 60000000,
    paused_reason: null, remaining_work_us: null,
  }]}, tag: 'active-job'},
  {fixture: {...structuredClone(nord), plots: nord.plots.map(p => p.number === 1 ? {
    ...p, condition: 600, repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000},
  } : p)}, tag: 'repair'},
];
const results = [];
for (const lang of ['pl', 'en']) {
  for (const {fixture, tag} of variants) {
    const before = await capture(4288, fixture, lang, tag, 'classic-before');
    const after = await capture(4289, fixture, lang, tag, 'classic-after');
    const match = before === after;
    results.push({lang, tag, before, after, match});
    writeFileSync(out + '/hash-' + lang + '-' + tag + '.json', JSON.stringify({before, after, match}, null, 2));
  }
}
sBase.httpServer.close();
sNow.httpServer.close();
const exit = results.every(r => r.match) ? 0 : 1;
console.log(JSON.stringify({results: results.map(({lang, tag, match}) => ({lang, tag, match})), exit}, null, 2));
process.exitCode = exit;