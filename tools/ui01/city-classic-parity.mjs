// Compare classic city DOM between base b64d3d1 and current (frozen clock, shared art pack).
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync, mkdirSync, cpSync, rmSync} from 'node:fs';
import {chromium} from 'playwright';
import {createRequire} from 'node:module';
import {spawnSync} from 'node:child_process';
import {syncArtPack} from './sync-art-pack.mjs';

const baseRoot = process.env.IW_CLASSIC_BASE || '/tmp/iw-ui03g-base';
const nordSrc = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
const out = 'output/playwright/ui-03g/parity';
mkdirSync(out, {recursive: true});
const email = 'parity@ui02.example.com';
const identity = {email, csrf: 'parity', role: 'player'};

function build(root, {cityTrial = false} = {}) {
  const script = cityTrial ? 'build:city-trial' : 'build';
  const r = spawnSync('pnpm', ['--dir', 'apps/web', script], {cwd: root, stdio: 'inherit'});
  if (r.status !== 0) process.exit(r.status ?? 1);
}

syncArtPack(baseRoot);
build(baseRoot, {cityTrial: true});
build(process.cwd());

function freeze(fixture) {
  const f = structuredClone(fixture);
  f.clock = {...f.clock, paused: true, speed: 1};
  return f;
}

const nord = freeze(nordSrc);
const winter = freeze({...structuredClone(nordSrc), survival: undefined,
  world: {...nordSrc.world, name: 'Winterhold', mode: 'foundation'}, name: 'Parity Winter'});
const season = {phase: 'awakening', end_us: nord.clock.game_us + 86400000000, successor_id: null, archived: false};

function job(overrides) {
  return {id: '11111111-1111-4111-8111-111111111111', plot: 2, building: 'housing', target_level: 1,
    kind: 'construction', status: 'active', started_us: nord.clock.game_us, due_us: nord.clock.game_us + 36000000000,
    paused_reason: null, remaining_work_us: null, cost: {steel: 150000, components: 5000}, ...overrides};
}

async function preview(root, port, {cityTrial = false} = {}) {
  return createRequire(import.meta.url)(root + '/apps/web/node_modules/vite').preview({
    configFile: false,
    root: cityTrial ? root + '/output' : root + '/apps/web',
    build: {outDir: cityTrial ? 'ui-03a-dist' : 'dist'},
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
    clone.querySelectorAll('button').forEach(b => {
      if (/UI-03A|Classic city view|Widok klasyczny|New city view|Nowy widok/i.test(b.textContent || '')) b.remove();
    });
    clone.querySelector('.command-feedback')?.replaceChildren();
    return clone.innerHTML.replace(/\s+/g, ' ').trim();
  });
}

function firstDiff(before, after) {
  if (before === after) return null;
  const len = Math.min(before?.length ?? 0, after?.length ?? 0);
  for (let i = 0; i < len; i++) {
    if (before[i] !== after[i]) {
      return {index: i, before: before.slice(i, i + 160), after: after.slice(i, i + 160)};
    }
  }
  return {index: len, before: `length ${before?.length}`, after: `length ${after?.length}`};
}

async function capture(port, fixture, lang, tag, label) {
  const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
  const page = await browser.newPage({viewport: {width: 1672, height: 941}});
  await mockRoutes(page, fixture);
  await page.goto('http://127.0.0.1:' + port + '/');
  await page.locator('.language select').selectOption(lang);
  await page.evaluate(({id, em}) => {
    localStorage.setItem('ironwinter-world:' + em, id);
    localStorage.setItem('ironwinter-city-view:' + em, 'classic');
  }, {id: fixture.world.id, em: email});
  await page.reload();
  if (await page.locator('.trial-playable').count()) {
    await page.getByRole('button', {name: /Classic city view|Widok klasyczny/i}).click();
  }
  await page.locator('.plot-grid').waitFor({timeout: 45000});
  await page.waitForLoadState('networkidle').catch(() => {});
  if (tag === 'ledger') {
    await page.locator('section.panel button.secondary').filter({hasText: /Resource ledger|Rejestr surowców/i}).click();
    await page.locator('section.panel h2').filter({hasText: /Resource ledger|Rejestr surowców/i}).waitFor();
    await page.waitForFunction(() => {
      const panel = [...document.querySelectorAll('section.panel')].find(s => /Resource ledger|Rejestr surowców/i.test(s.innerText));
      if (!panel) return false;
      const text = panel.innerText;
      return !/Łączenie|Connecting|waiting/i.test(text);
    }, {timeout: 15000});
  }
  if (tag === 'locked-plot') await page.locator('.plot-grid button').nth(11).click();
  if (tag === 'paused-job') await page.locator('.plot-grid button').nth(4).click();
  if (tag === 'repair') await page.locator('.plot-grid button').nth(1).click();
  if (tag === 'active-job') await page.locator('.plot-grid button').nth(2).click();
  const html = await cityScreenDigest(page);
  const hash = createHash('sha256').update(html || '').digest('hex');
  const grid = page.locator('.plot-grid');
  await grid.waitFor();
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(200);
  await grid.screenshot({path: out + '/' + label + '-' + lang + '-' + tag + '.png'});
  await browser.close();
  return {hash, html};
}

const variants = [
  {fixture: nord, tag: 'survival'},
  {fixture: winter, tag: 'foundation'},
  {fixture: {...nord, jobs: [job({})]}, tag: 'active-job'},
  {fixture: {...nord, plots: nord.plots.map(p => p.number === 1 ? {
    ...p, condition: 600, repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000},
  } : p), jobs: []}, tag: 'repair'},
  {fixture: {...nord, plots: nord.plots.map(p => p.number === 4 ? {...p, building: 'coal_mine', level: 1, workers: 2} : p),
    jobs: [job({plot: 4, building: 'coal_mine', target_level: 2, paused_reason: 'workforce', remaining_work_us: 12000000000})]}, tag: 'paused-job'},
  {fixture: nord, tag: 'ledger'},
  {fixture: nord, tag: 'locked-plot'},
  {fixture: {...nord, construction_capacity: 1, jobs: [job({plot: 3, building: 'coal_mine'})]}, tag: 'full-queue'},
];

async function pixelDiffRatio(page, pathA, pathB) {
  const a = readFileSync(pathA).toString('base64');
  const b = readFileSync(pathB).toString('base64');
  return page.evaluate(async ({a, b}) => {
    const load = src => new Promise((res, rej) => {
      const img = new Image();
      img.onload = () => res(img);
      img.onerror = () => rej(new Error('image load failed'));
      img.src = src;
    });
    const [i1, i2] = await Promise.all([load(a), load(b)]);
    const w = i1.width, h = i1.height;
    if (w !== i2.width || h !== i2.height) return 1;
    const canvas = (img, target) => { target.width = w; target.height = h; target.getContext('2d').drawImage(img, 0, 0); };
    const c1 = document.createElement('canvas'); const c2 = document.createElement('canvas');
    canvas(i1, c1); canvas(i2, c2);
    const d1 = c1.getContext('2d').getImageData(0, 0, w, h).data;
    const d2 = c2.getContext('2d').getImageData(0, 0, w, h).data;
    let diff = 0;
    for (let i = 0; i < d1.length; i += 4) {
      if (Math.abs(d1[i] - d2[i]) > 2 || Math.abs(d1[i + 1] - d2[i + 1]) > 2 || Math.abs(d1[i + 2] - d2[i + 2]) > 2) diff++;
    }
    return diff / (w * h);
  }, {a: `data:image/png;base64,${a}`, b: `data:image/png;base64,${b}`});
}

const sBase = await preview(baseRoot, 4288, {cityTrial: true});
const sNow = await preview(process.cwd(), 4289);
const compareBrowser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const comparePage = await compareBrowser.newPage();
const results = [];
let exit = 0;
for (const lang of ['pl', 'en']) {
  for (const {fixture, tag} of variants) {
    const before = await capture(4288, fixture, lang, tag, 'classic-before');
    const after = await capture(4289, fixture, lang, tag, 'classic-after');
    const shotBefore = out + `/classic-before-${lang}-${tag}.png`;
    const shotAfter = out + `/classic-after-${lang}-${tag}.png`;
    const pixelExact = createHash('sha256').update(readFileSync(shotBefore)).digest('hex')
      === createHash('sha256').update(readFileSync(shotAfter)).digest('hex');
    const pixelDiff = await pixelDiffRatio(comparePage, shotBefore, shotAfter);
    const pixelMatch = pixelExact || pixelDiff <= 0.003;
    const domMatch = before.hash === after.hash;
    const match = domMatch && pixelMatch;
    const row = {lang, tag, match, before: before.hash, after: after.hash, pixelMatch, pixelExact, pixelDiff, domMatch};
    if (!match) {
      exit = 1;
      const diff = firstDiff(before.html, after.html);
      row.firstDiff = diff;
      writeFileSync(out + `/diff-${lang}-${tag}.json`, JSON.stringify(diff, null, 2));
      console.error('PARITY MISMATCH', lang, tag, diff);
    }
    results.push(row);
    writeFileSync(out + '/hash-' + lang + '-' + tag + '.json',
      JSON.stringify({before: before.hash, after: after.hash, pixelMatch, domMatch: before.hash === after.hash, match}, null, 2));
  }
}
await compareBrowser.close();
sBase.httpServer.close();
sNow.httpServer.close();
console.log(JSON.stringify({results: results.map(({lang, tag, match}) => ({lang, tag, match})), exit}, null, 2));
process.exitCode = exit;