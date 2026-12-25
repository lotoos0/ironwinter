// MERGE-02B: city survival / quests navigation from shell (intercepted).
import {chromium} from 'playwright';
import {readFileSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import assert from 'node:assert/strict';
import {openPlayableCity, startWebPreview, switchToClassicCity} from './playable-city.mjs';

const build = spawnSync('pnpm', ['--dir', 'apps/web', 'build'], {stdio: 'inherit'});
if (build.status !== 0) process.exit(build.status ?? 1);

const base = JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json', 'utf8'));
base.clock = {...base.clock, paused: true};
const season = {phase: 'awakening', end_us: base.clock.game_us + 86400000000, successor_id: null, archived: false};
const email = 'nav-panels@ui02.example.com';

const researchStub = {
  clock: base.clock,
  facility_level: 1,
  research_support_enabled: false,
  research_support_permille: 0,
  jobs: [],
  options: [],
  cancel_refund_percent: 50,
  output_bonuses: {},
  modifiers: {},
  catching_up: false,
};
const militaryUnit = {
  tier: 1, role: 'infantry', movement: 'foot', manpower: 1, training_workers: 1,
  food_per_hour: 0, fuel_per_hour: 0, requires: {},
  hp: 100, soft_attack: 10, hard_attack: 0, air_attack: 0, siege_attack: 0,
  armor: 0, penetration: 0, speed: 100, range: 1, recon: 1, frost_resistance: 0, cargo: 0,
};
const militaryStub = {
  clock: base.clock,
  catching_up: false,
  quantity_scale: base.quantity_scale,
  balances: base.balances,
  mobilized: 0,
  available_manpower: 100,
  supply_permille: 1000,
  food_per_hour: 0,
  fuel_per_hour: 0,
  training: [],
  armies: [],
  army_limit: 4,
  catalog: [{
    unit: 'frost_riflemen',
    definition: militaryUnit,
    unit_cost: {steel: 1000},
    eligible_plots: [0, 1],
    research_unlocked: true,
    faction_unlocked: true,
    research_requirement: 'field_training',
  }],
};

function apiRoute(route) {
  const path = new URL(route.request().url()).pathname;
  if (path.endsWith('/auth/session') || path.endsWith('/auth/login')) {
    return route.fulfill({json: {email, csrf: 'nav', role: 'player'}});
  }
  if (path === '/api/v1/worlds' || path.startsWith('/api/v1/worlds?')) {
    return route.fulfill({json: [{id: base.world.id, name: base.world.name, joined: true, mode: 'public', speed: 5}]});
  }
  if (path.endsWith('/city')) return route.fulfill({json: base});
  if (path.endsWith('/season')) return route.fulfill({json: season});
  if (path.endsWith('/research')) return route.fulfill({json: researchStub});
  if (path.endsWith('/military')) return route.fulfill({json: militaryStub});
  if (path.endsWith('/quests')) return route.fulfill({json: []});
  return route.fulfill({json: []});
}

async function shellPage(page, view) {
  await page.route('**/api/v1/**', apiRoute);
  await page.goto('http://127.0.0.1:4191/');
  await page.evaluate(({id, em, viewPref}) => {
    localStorage.setItem('language', 'en');
    localStorage.setItem(`ironwinter-world:${em}`, id);
    if (viewPref) localStorage.setItem(`ironwinter-city-view:${em}`, viewPref);
  }, {id: base.world.id, em: email, viewPref: view === 'modern' ? 'modern' : 'classic'});
  await page.reload();
  if (view === 'modern') await openPlayableCity(page, page.locator.bind(page), email);
  else await page.locator('.plot-grid').waitFor({timeout: 60000});
}

async function ensureShellNav(page) {
  const toggle = page.locator('#rail-trigger');
  if (await toggle.isVisible() && (await toggle.getAttribute('aria-expanded')) !== 'true') {
    await toggle.click();
  }
}

async function gotoPage(page, which) {
  await ensureShellNav(page);
  const buttons = {research: /^Research$/i, military: /^Military$/i};
  await page.locator('#destinations').getByRole('button', {name: buttons[which]}).click();
  await page.getByRole('heading', {name: buttons[which]}).waitFor();
  assert.equal(await page.locator('.trial-playable').count(), 0, `should leave city on ${which}`);
}

async function clickProduction(page) {
  await ensureShellNav(page);
  await page.locator('#destinations').getByRole('button', {name: /^Production$/i}).click();
}

async function clickQuests(page) {
  await ensureShellNav(page);
  await page.locator('#destinations').getByRole('button', {name: /^Season quests$/i}).click();
}

async function clickCity(page) {
  await ensureShellNav(page);
  await page.locator('#destinations').getByRole('button', {name: /^City$/i}).click();
}

async function waitFocused(page, id) {
  await page.waitForFunction(focusId => {
    const el = document.getElementById(focusId);
    return el && document.activeElement === el;
  }, id, {timeout: 15000});
}

function attachReactDepthGuard(page) {
  const errors = [];
  page.on('console', msg => {
    const text = msg.text();
    if (/Maximum update depth exceeded/i.test(text)) errors.push(text);
  });
  page.on('pageerror', err => {
    if (/Maximum update depth exceeded/i.test(err.message)) errors.push(err.message);
  });
  return errors;
}

async function assertSettlesWithoutUpdateStorm(page, label, errors) {
  await page.waitForTimeout(2000);
  assert.equal(errors.length, 0, `${label}: react update depth error — ${errors[0] ?? ''}`);
}

async function focusElsewhereAndScrollTop(page) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await ensureShellNav(page);
  await page.locator('#destinations').getByRole('button', {name: /^City$/i}).focus();
  await page.waitForFunction(() => document.activeElement?.textContent?.match(/^City$/i));
}

async function assertInCityShellFocus(page, view, headingId, click) {
  for (let round = 0; round < 3; round += 1) {
    await focusElsewhereAndScrollTop(page);
    await click(page);
    if (view === 'modern') await assertModernPanel(page, headingId);
    else await assertClassicFocus(page, headingId);
  }
}

async function assertModernPanel(page, id) {
  await page.locator('.trial-playable').waitFor();
  await page.locator(`.trial-panels-body #${id}`).waitFor({state: 'visible'});
  await waitFocused(page, id);
}

async function assertClassicFocus(page, id) {
  await page.locator('.plot-grid').waitFor();
  await page.locator(`#${id}`).waitFor({state: 'visible'});
  await waitFocused(page, id);
}

const server = await startWebPreview(4191, {proxy: false});
const browser = await chromium.launch();
try {
  const modern = await browser.newPage({viewport: {width: 1672, height: 941}});
  const modernDepthErrors = attachReactDepthGuard(modern);
  await shellPage(modern, 'modern');
  await assertSettlesWithoutUpdateStorm(modern, 'idle modern city', modernDepthErrors);
  for (const from of ['research', 'military']) {
    await gotoPage(modern, from);
    await clickProduction(modern);
    await assertModernPanel(modern, 'survival-heading');
    await gotoPage(modern, from);
    await clickQuests(modern);
    await assertModernPanel(modern, 'quest-heading');
  }

  await gotoPage(modern, 'research');
  await clickProduction(modern);
  await assertModernPanel(modern, 'survival-heading');
  const questsTab = modern.locator('.trial-panel-tabs').getByRole('tab', {name: /^Season quests$/i});
  await questsTab.click();
  assert.equal(await modern.evaluate(() => document.activeElement?.getAttribute('role')), 'tab');
  assert.notEqual(await modern.evaluate(() => document.activeElement?.id), 'quest-heading');

  await clickProduction(modern);
  await waitFocused(modern, 'survival-heading');

  await gotoPage(modern, 'research');
  await clickProduction(modern);
  await waitFocused(modern, 'survival-heading');
  await modern.getByRole('button', {name: /^Classic city view$/i}).click();
  await modern.locator('.plot-grid').waitFor();
  await gotoPage(modern, 'military');
  await clickCity(modern);
  await modern.locator('.plot-grid').waitFor();
  assert.notEqual(await modern.evaluate(() => document.activeElement?.id ?? ''), 'survival-heading');

  await modern.close();

  const classic = await browser.newPage({viewport: {width: 1672, height: 941}});
  const classicDepthErrors = attachReactDepthGuard(classic);
  await shellPage(classic, 'classic');
  await assertSettlesWithoutUpdateStorm(classic, 'idle classic city', classicDepthErrors);
  await assertInCityShellFocus(classic, 'classic', 'survival-heading', clickProduction);
  await assertInCityShellFocus(classic, 'classic', 'quest-heading', clickQuests);
  for (const from of ['research', 'military']) {
    await gotoPage(classic, from);
    await clickProduction(classic);
    await assertClassicFocus(classic, 'survival-heading');
    await gotoPage(classic, from);
    await clickQuests(classic);
    await assertClassicFocus(classic, 'quest-heading');
  }

  await gotoPage(classic, 'military');
  await clickCity(classic);
  await classic.locator('.plot-grid').waitFor();
  assert.equal(await classic.locator('.trial-panels-body').count(), 0, 'plain City must not open a panel in classic view');

  await gotoPage(classic, 'research');
  await clickProduction(classic);
  await assertClassicFocus(classic, 'survival-heading');
  await classic.getByRole('button', {name: /New city view|Nowy widok/i}).click();
  await classic.locator('.trial-playable').waitFor();
  assert.equal(await classic.locator('.trial-panels-body').count(), 0, 'classic panel request must not stick in modern view');

  const modernPlain = await browser.newPage({viewport: {width: 1672, height: 941}});
  await shellPage(modernPlain, 'modern');
  await gotoPage(modernPlain, 'military');
  await clickCity(modernPlain);
  await modernPlain.locator('.trial-playable').waitFor();
  assert.equal(await modernPlain.locator('.trial-panels-body').count(), 0, 'plain City must not open a panel in modern view');
  await modernPlain.close();

  await classic.close();
  console.log('city-nav-panels: modern and classic shell panel focus, in-city classic repeats, no update storm');
} finally {
  await browser.close();
  await server.close();
}