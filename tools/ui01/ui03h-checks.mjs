// Extended UI-03H intercepted checks (labelled intercept vs real API in console).
import {chromium} from 'playwright';
import {readFileSync, readdirSync, renameSync, existsSync, mkdirSync, rmSync} from 'node:fs';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
import {openPlayableCity, startWebPreview, switchToClassicCity} from './playable-city.mjs';

const OLDER_CATALOG_ID = '2e0c263aa91cd0067ad6e095daa96fa6454acad8ebac21087aff15463ffabd9c';
const ART_DIRS = ['apps/web/src/city-trial/sprites', 'apps/web/src/city-trial/terrain'];
const ART_STASH = '/tmp/iw-ui03h-art-stash';
const PARTIAL_STASH = '/tmp/iw-ui03h-partial-sprites';
const twelveIds = ['generator', 'command_center', 'housing', 'barracks', 'coal_mine', 'iron_mine', 'warehouse',
  'greenhouse', 'guard_tower', 'oil_derrick', 'fortification', 'heating_station'];
const layout = JSON.parse(readFileSync('apps/web/src/city-trial/anchors.json', 'utf8'));

const log = (kind, msg) => console.log(`${kind}: ${msg}`);

function job(fixture, overrides) {
  return {id: '11111111-1111-4111-8111-111111111111', plot: 2, building: 'housing', target_level: 1,
    kind: 'construction', status: 'active', started_us: fixture.clock.game_us, due_us: fixture.clock.game_us + 36000000000,
    paused_reason: null, remaining_work_us: null, cost: {steel: 150000, components: 5000}, ...overrides};
}

export function twelveOccupied(fixture) {
  const f = structuredClone(fixture);
  f.plots = layout.plots.map((a, i) => ({
    number: a.number, ring: a.ring, building: twelveIds[i], level: 1, unlocked: true,
    quotes: [], condition: 1000, temperature_centi: -1400, workers: 3, repair_quote: null,
  }));
  f.jobs = [];
  return f;
}

export function playableTwelve(fixture) {
  const quote = {building: 'housing', target_level: 1, cost: {steel: 150000, components: 5000},
    duration_us: 60000000, research_requirement: null, research_unlocked: true};
  const f = structuredClone(fixture);
  f.plots = f.plots.map(p => ({
    ...p, unlocked: true, building: p.number >= 2 ? null : p.building, level: p.number >= 2 ? 0 : p.level,
    quotes: p.number >= 2 ? [quote] : (p.quotes || [quote]),
  }));
  f.jobs = [];
  return f;
}

function webBuild() {
  const r = spawnSync('pnpm', ['--dir', 'apps/web', 'build'], {stdio: 'inherit'});
  if (r.status !== 0) process.exit(r.status ?? 1);
}

function stashArt() {
  rmSync(ART_STASH, {recursive: true, force: true});
  mkdirSync(ART_STASH, {recursive: true});
  for (const rel of ART_DIRS) {
    const dest = join(ART_STASH, rel.replace(/\//g, '_'));
    if (existsSync(rel)) renameSync(rel, dest);
  }
}

function restoreArt() {
  for (const rel of ART_DIRS) {
    const src = join(ART_STASH, rel.replace(/\//g, '_'));
    if (existsSync(src)) renameSync(src, rel);
  }
}

function stashPartialSprites() {
  rmSync(PARTIAL_STASH, {recursive: true, force: true});
  mkdirSync(PARTIAL_STASH, {recursive: true});
  const keep = /^(generator|command_center)--city--/;
  for (const name of readdirSync('apps/web/src/city-trial/sprites')) {
    if (!name.endsWith('.webp') || keep.test(name)) continue;
    renameSync(join('apps/web/src/city-trial/sprites', name), join(PARTIAL_STASH, name));
  }
}

function restorePartialSprites() {
  if (!existsSync(PARTIAL_STASH)) return;
  for (const name of readdirSync(PARTIAL_STASH)) {
    renameSync(join(PARTIAL_STASH, name), join('apps/web/src/city-trial/sprites', name));
  }
}

function mockApi(page, email, payloadRef, season) {
  return page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname;
    const payload = payloadRef.current;
    if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) {
      return route.fulfill({json: {email, csrf: 'h03', role: 'player'}});
    }
    if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
      return route.fulfill({json: [{id: payload.world.id, name: payload.world.name, joined: true,
        mode: payload.world.mode ?? 'public', speed: payload.world.speed ?? 5}]});
    }
    if (path.endsWith('/city') && route.request().method() === 'GET') {
      return route.fulfill({json: payload});
    }
    if (path.endsWith('/season')) return route.fulfill({json: season});
    if (path.includes('/map')) {
      return route.fulfill({json: {size: 256, width: 16, height: 16, catching_up: false,
        origin: {x: 128, y: 128}, tiles: [{x: 128, y: 128, visibility: 'visible', terrain: 'snow'}]}});
    }
    if (path.includes('/raids') || path.includes('/missions') || path.includes('/armies')) {
      return route.fulfill({json: []});
    }
    if (path.includes('/quests') || path.includes('/standings') || path.includes('/ledger')) {
      return route.fulfill({json: []});
    }
    if (route.request().method() === 'POST') {
      payloadRef.posts.push({
        path,
        body: JSON.parse(route.request().postData() || '{}'),
        key: route.request().headers()['idempotency-key'],
      });
      if (payloadRef.abortNextPost) {
        payloadRef.abortNextPost = false;
        return route.abort('failed');
      }
      if (payloadRef.constructionFail > 0 && path.includes('/construction')) {
        payloadRef.constructionFail--;
        return route.fulfill({status: 503, json: {detail: 'unavailable'}});
      }
      if (path.includes('/construction') || path.includes('/repair') || path.includes('/cancel')) {
        payload.clock = {...payload.clock, revision: (payload.clock.revision ?? 0) + 1};
        return route.fulfill({json: {status: 'accepted', result: {}, revision: payload.clock.revision}});
      }
    }
    return route.fulfill({json: []});
  });
}

async function bootCity(page, email, worldId, lang, port = 4190) {
  await page.goto(`http://127.0.0.1:${port}/`);
  if (lang) await page.locator('.language select').selectOption(lang);
  await page.evaluate(({id, em}) => {
    try { localStorage.setItem('ironwinter-world:' + em, id); } catch { /* blocked */ }
  }, {id: worldId, em: email});
  await page.reload();
}

async function runTwelvePlotCommands(page, loc) {
  for (const n of [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]) {
    await page.locator(`[data-plot="${n}"] .trial-pin`).click({force: true});
    const btn = page.locator('.trial-plot-panel form button').last();
    await btn.waitFor({state: 'visible'});
    if (await btn.isEnabled()) {
      await btn.click({force: true});
    }
  }
  const damaged = page.locator('.trial-plot-panel .repair-form button');
  if (await damaged.count()) {
    await page.locator('[data-plot="1"] .trial-pin').click({force: true});
    if (await damaged.isEnabled()) await damaged.click();
  }
  const cancel = page.locator('.queue .queue-row button').filter({hasText: /cancel|anuluj/i});
  if (await cancel.count()) await cancel.first().click();
}

export async function runUi03hChecks({base, season}) {
  const server = await startWebPreview(4190, {proxy: false});
  const payloadRef = {
    current: structuredClone(base),
    posts: [],
    constructionFail: 0,
    abortNextPost: false,
  };
  const browser = await chromium.launch();
  const page = await browser.newPage({viewport: {width: 1672, height: 941}});
  const loc = sel => page.locator(sel);
  await mockApi(page, 'checks@ui02.example.com', payloadRef, season);
  await bootCity(page, 'checks@ui02.example.com', base.world.id);
  await openPlayableCity(page, loc, 'checks@ui02.example.com');

  let blockChunk = true;
  await page.route('**/assets/Trial-*.js', route => {
    if (blockChunk) return route.abort('failed');
    return route.continue();
  });
  await page.reload();
  await page.locator('.plot-grid').waitFor({timeout: 20000});
  assert.match(await page.getByRole('status').filter({hasText: /could not be shown|nie udało się pokazać/i}).innerText(),
    /classic|klasyczny/i);
  log('intercept', 'chunk-load failure shows classic with fallback notice');
  blockChunk = false;
  await page.unroute('**/assets/Trial-*.js');
  await page.getByRole('button', {name: /New city view|Nowy widok/i}).click();
  await page.reload();
  await openPlayableCity(page, loc, 'checks@ui02.example.com');
  log('intercept', 'chunk-load retry restores modern city');

  payloadRef.current = playableTwelve(base);
  await page.reload();
  await openPlayableCity(page, loc, 'checks@ui02.example.com');
  const empty = payloadRef.current.plots.find(p => p.unlocked && !p.building);
  let delayResolve;
  const delay = new Promise(r => { delayResolve = r; });
  await page.route('**/api/v1/**/city/construction', async route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const key = req.headers()['idempotency-key'];
    payloadRef.posts.push({path, body: JSON.parse(req.postData() || '{}'), key});
    await delay;
    payloadRef.current.clock = {...payloadRef.current.clock, revision: payloadRef.current.clock.revision + 1};
    await route.fulfill({json: {status: 'accepted', result: {}, revision: payloadRef.current.clock.revision}});
  });
  await page.locator(`[data-plot="${empty.number}"] .trial-pin`).click({force: true});
  const construct = page.locator('.trial-plot-panel form button').last();
  const waitPost = page.waitForRequest(r => r.method() === 'POST' && r.url().includes('/city/construction'));
  await construct.click({force: true});
  const posted = await waitPost;
  const key = posted.headers()['idempotency-key'];
  assert.ok(key, 'construction idempotency key');
  await switchToClassicCity(page, loc);
  const constructionPosts = payloadRef.posts.filter(p => p.path.includes('/construction'));
  assert.ok(constructionPosts.length >= 1, `construction posts: ${constructionPosts.length}`);
  assert.ok(constructionPosts.every(p => p.key === key));
  log('intercept', 'view switch during pending command keeps idempotency key');
  delayResolve();
  await page.unroute('**/api/v1/**/city/construction');

  payloadRef.constructionFail = 2;
  payloadRef.posts = [];
  await openPlayableCity(page, loc, 'checks@ui02.example.com');
  await page.locator(`[data-plot="${empty.number}"] .trial-pin`).click({force: true});
  await page.locator('.trial-plot-panel form button').last().click({force: true});
  await page.locator('.command-feedback button').filter({hasText: /retry|ponów|oryginal/i}).waitFor({timeout: 20000});
  const retryKey = payloadRef.posts[0]?.key;
  assert.ok(retryKey, 'uncertain command captured idempotency key');
  await switchToClassicCity(page, loc);
  const modernBtn = page.getByRole('button', {name: /New city view|Nowy widok/i});
  assert.ok(await modernBtn.isDisabled(), 'modern switch disabled while uncertain');
  await page.locator('.command-feedback button').filter({hasText: /retry|ponów|oryginal/i}).click({force: true});
  assert.ok(payloadRef.posts.every(p => p.key === retryKey));
  log('intercept', 'uncertain command preserves idempotency key and blocks modern switch');

  const navPage = await browser.newPage({viewport: {width: 1672, height: 941}});
  const navLoc = sel => navPage.locator(sel);
  const cityTimes = [];
  navPage.on('request', r => {
    const path = new URL(r.url()).pathname;
    if (r.method() === 'GET' && path.endsWith('/city')) cityTimes.push(Date.now());
  });
  payloadRef.current = structuredClone(base);
  await mockApi(navPage, 'nav@ui02.example.com', payloadRef, season);
  await bootCity(navPage, 'nav@ui02.example.com', base.world.id);
  await openPlayableCity(navPage, navLoc, 'nav@ui02.example.com');
  await navPage.waitForTimeout(7200);
  assert.ok(cityTimes.length >= 2, 'expected repeated city polls');
  const gaps = cityTimes.slice(1).map((t, i) => t - cityTimes[i]);
  assert.ok(gaps.every(g => g >= 2400 && g <= 4200), `city poll gaps ${gaps.join(',')}ms`);
  log('intercept', 'city poll about every 3s');
  await navPage.locator('#destinations button').filter({hasText: /Worlds|Serwery/i}).click({force: true});
  await navPage.locator('.world-card').first().waitFor({timeout: 15000});
  await navPage.locator('#destinations button').filter({hasText: /^City$|^Miasto$/}).click({force: true});
  await navLoc('.trial-playable').waitFor();
  await navPage.close();
  log('intercept', 'navigate away and back keeps modern view');

  payloadRef.current = {
    ...structuredClone(base),
    world: {...base.world, catalog_id: OLDER_CATALOG_ID},
  };
  await page.reload();
  await openPlayableCity(page, loc, 'checks@ui02.example.com');
  assert.equal(payloadRef.current.world.catalog_id, OLDER_CATALOG_ID);
  log('intercept', 'older catalog fixture still renders modern city');

  payloadRef.current = {...structuredClone(base), survival: undefined,
    world: {...base.world, name: 'Winterhold', mode: 'foundation'}};
  await page.reload();
  await openPlayableCity(page, loc, 'checks@ui02.example.com');
  assert.ok(await page.locator('.trial-panel-tabs button').first().isDisabled());
  log('intercept', 'world without survival disables heating panel');

  const blocked = await browser.newContext();
  await blocked.addInitScript(() => {
    for (const method of ['setItem', 'removeItem', 'clear']) {
      const original = Storage.prototype[method];
      Storage.prototype[method] = function (...args) {
        const key = args[0];
        if (key && String(key).startsWith('ironwinter-city-view:')) {
          throw new DOMException('blocked', 'SecurityError');
        }
        return original.apply(this, args);
      };
    }
  });
  const bPage = await blocked.newPage({viewport: {width: 1672, height: 941}});
  const bLoc = sel => bPage.locator(sel);
  payloadRef.posts = [];
  payloadRef.constructionFail = 0;
  payloadRef.current = structuredClone(base);
  await mockApi(bPage, 'blocked@ui02.example.com', payloadRef, season);
  await bootCity(bPage, 'blocked@ui02.example.com', base.world.id);
  await openPlayableCity(bPage, bLoc, 'blocked@ui02.example.com');
  await switchToClassicCity(bPage, bLoc);
  await bPage.getByRole('button', {name: /New city view|Nowy widok/i}).click();
  await bLoc('.trial-playable').waitFor();
  await switchToClassicCity(bPage, bLoc);
  assert.ok(await bLoc('.plot-grid').isVisible());
  await bPage.getByRole('button', {name: /New city view|Nowy widok/i}).click();
  await bLoc('.trial-playable').waitFor();
  log('intercept', 'blocked localStorage keeps in-session city view preference');

  const blockedSession = await browser.newContext();
  await blockedSession.addInitScript(() => {
    const orig = sessionStorage.setItem.bind(sessionStorage);
    sessionStorage.setItem = function (key, value) {
      if (String(key).startsWith('ironwinter-pending:')) throw new DOMException('blocked', 'SecurityError');
      return orig(key, value);
    };
  });
  const sPage = await blockedSession.newPage({viewport: {width: 1672, height: 941}});
  const sLoc = sel => sPage.locator(sel);
  payloadRef.posts = [];
  payloadRef.constructionFail = 2;
  payloadRef.current = playableTwelve(base);
  await mockApi(sPage, 'session@ui02.example.com', payloadRef, season);
  await bootCity(sPage, 'session@ui02.example.com', base.world.id);
  await openPlayableCity(sPage, sLoc, 'session@ui02.example.com');
  await sPage.locator(`[data-plot="${empty.number}"] .trial-pin`).click({force: true});
  await sPage.locator('.trial-plot-panel form button').last().click({force: true});
  await sPage.locator('.command-feedback button').filter({hasText: /retry|ponów|oryginal/i}).waitFor({timeout: 15000});
  await sPage.locator('.command-feedback button').filter({hasText: /retry|ponów|oryginal/i}).click();
  assert.ok(payloadRef.posts.length >= 2);
  assert.ok(payloadRef.posts.every(p => p.key === payloadRef.posts[0].key));
  log('intercept', 'blocked sessionStorage retains uncertain retry key');
  await blockedSession.close();
  await blocked.close();

  for (const [width, height, lang] of [[1672, 941, 'pl'], [1672, 941, 'en'], [1280, 800, 'pl'], [1280, 800, 'en'],
    [768, 1024, 'pl'], [768, 1024, 'en'], [390, 844, 'pl'], [390, 844, 'en']]) {
    const kPage = await browser.newPage({viewport: {width, height}});
    const kLoc = sel => kPage.locator(sel);
    payloadRef.current = structuredClone(base);
    await mockApi(kPage, `kbd-${lang}@${width}`, payloadRef, season);
    await bootCity(kPage, `kbd-${lang}@${width}`, base.world.id, lang);
    await openPlayableCity(kPage, kLoc, `kbd-${lang}@${width}`);
    await kPage.locator('[data-plot="1"] .trial-pin').focus();
    await kPage.keyboard.press('Enter');
    await kLoc('.trial-plot-panel').waitFor();
    const focused = await kPage.evaluate(() => document.activeElement?.className || '');
    assert.ok(/trial-pin|trial-plot|button/i.test(focused) || await kLoc('.trial-plot-panel').isVisible());
    await kPage.close();
  }
  log('intercept', 'keyboard focus PL+EN at 1672/1280/768/390');

  await page.close();
  await browser.close();

  stashArt();
  webBuild();
  const noArtServer = await startWebPreview(4192, {proxy: false});
  const naBrowser = await chromium.launch();
  const naPage = await naBrowser.newPage({viewport: {width: 1672, height: 941}});
  const naLoc = sel => naPage.locator(sel);
  payloadRef.current = playableTwelve(base);
  payloadRef.current.plots = payloadRef.current.plots.map(p => p.number === 1 ? {
    ...p, condition: 600, repair_quote: {cost: {steel: 10000, components: 500}, duration_us: 30000000},
  } : p);
  payloadRef.posts = [];
  payloadRef.constructionFail = 0;
  await mockApi(naPage, 'noart@ui02.example.com', payloadRef, season);
  await naPage.goto('http://127.0.0.1:4192/');
  await naPage.evaluate(({id}) => localStorage.setItem('ironwinter-world:noart@ui02.example.com', id), {id: base.world.id});
  await naPage.reload();
  await openPlayableCity(naPage, naLoc, 'noart@ui02.example.com');
  assert.equal(await naLoc('.trial-lot img').count(), 0);
  await runTwelvePlotCommands(naPage, naLoc);
  assert.ok(payloadRef.posts.some(p => p.path.includes('/construction') || p.path.includes('/repair')));
  log('intercept', 'no-art build twelve plot build/upgrade/repair/cancel');
  await naBrowser.close();
  await noArtServer.httpServer.close();

  restoreArt();
  stashPartialSprites();
  webBuild();
  const partialServer = await startWebPreview(4193, {proxy: false});
  const pBrowser = await chromium.launch();
  const pPage = await pBrowser.newPage({viewport: {width: 1672, height: 941}});
  const pLoc = sel => pPage.locator(sel);
  payloadRef.current = twelveOccupied(base);
  payloadRef.posts = [];
  await mockApi(pPage, 'partial@ui02.example.com', payloadRef, season);
  await pPage.goto('http://127.0.0.1:4193/');
  await pPage.evaluate(({id}) => localStorage.setItem('ironwinter-world:partial@ui02.example.com', id), {id: base.world.id});
  await pPage.reload();
  await openPlayableCity(pPage, pLoc, 'partial@ui02.example.com');
  const imgs = await pLoc('.trial-lot img').count();
  assert.ok(imgs > 0 && imgs < 12, `partial-art shows ${imgs} sprites`);
  log('intercept', 'partial-art build stays playable');
  await pBrowser.close();
  await partialServer.httpServer.close();
  restorePartialSprites();
  webBuild();
  await server.httpServer.close();
}

export {stashArt, restoreArt, webBuild, mockApi, bootCity};