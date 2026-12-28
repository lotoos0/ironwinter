// Real API: verify server state after construction, upgrade, cancel, repair and heating.
import {chromium} from 'playwright';
import {createRequire} from 'node:module';
import {randomBytes} from 'node:crypto';
import {execSync} from 'node:child_process';
import assert from 'node:assert/strict';

const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile: false, root: 'output', build: {outDir: 'ui-03a-dist'},
  preview: {host: '127.0.0.1', port: 4188, strictPort: true,
    proxy: {'/api': {target: 'http://127.0.0.1:8193', ws: true}}},
});
const player = 'verify' + Date.now() + '@ui03.example.com', password = randomBytes(20).toString('hex');

async function post(page, path, body) {
  return page.evaluate(async ({path, body}) => {
    const session = await fetch('/api/v1/auth/session').then(r => r.json());
    const res = await fetch('/api/v1' + path, {
      method: 'POST', credentials: 'include',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf, 'Idempotency-Key': crypto.randomUUID()},
      body: JSON.stringify(body),
    });
    const text = await res.text();
    let json = null;
    try { json = JSON.parse(text); } catch { /* non-json */ }
    return {status: res.status, json, text};
  }, {path, body});
}
async function getCity(page, worldId) {
  return page.evaluate(async worldId => {
    const r = await fetch(`/api/v1/worlds/${worldId}/city`, {credentials: 'include'});
    return {status: r.status, json: await r.json()};
  }, worldId);
}
async function register(page) {
  await page.goto('http://127.0.0.1:4188/');
  await page.locator('[name=email]').fill(player);
  await page.locator('[name=password]').fill(password);
  await page.locator('[value=register]').click();
  await page.waitForResponse(r => r.url().endsWith('/auth/register'));
  await page.locator('[value=login]').click();
  await page.locator('.world-card').first().waitFor();
}
async function joinWorld(page, world, name) {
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

function sqlPlotCondition(worldId, cityId, plot, condition) {
  execSync(`sudo docker exec iwui02-db-1 psql -U ironwinter -d ironwinter_test -c ` +
    JSON.stringify(`UPDATE plots SET condition = ${condition} WHERE world_id = '${worldId}' AND city_id = '${cityId}' AND number = ${plot};`),
    {stdio: 'pipe'});
}

const browser = await chromium.launch({channel: 'msedge', args: ['--no-proxy-server']});
const page = await browser.newPage();
try {
  await register(page);
  const nord = await joinWorld(page, 'Nordhafen', 'Verify Nord');
  const wid = nord.world.id;
  const empty = nord.plots.find(p => p.unlocked && !p.building);
  const building = empty.quotes.find(q => q.research_unlocked !== false).building;
  const c1 = await post(page, `/worlds/${wid}/city/construction`, {
    plot: empty.number, building, expected_revision: nord.clock.revision});
  assert.equal(c1.status, 200, c1.text);
  let city = (await getCity(page, wid)).json;
  const job1 = city.jobs.find(j => j.status === 'active' && j.plot === empty.number);
  assert.equal(city.plots.find(p => p.number === empty.number).building, building);
  if (job1) {
    const cancel = await post(page, `/worlds/${wid}/jobs/${job1.id}/cancel`, {expected_revision: city.clock.revision});
    assert.equal(cancel.status, 200, cancel.text);
    let inactive = false;
    for (let i = 0; i < 20; i++) {
      city = (await getCity(page, wid)).json;
      const j = city.jobs.find(x => x.id === job1.id);
      if (!j || j.status !== 'active') { inactive = true; break; }
      await page.waitForTimeout(250);
    }
    assert.ok(inactive, 'cancelled job not active on server');
  } else {
    assert.equal(city.plots.find(p => p.number === empty.number).level, 0, 'finished construction leaves level 0');
  }

  const cc = city.plots.find(p => p.building === 'command_center');
  const c2 = await post(page, `/worlds/${wid}/city/construction`, {
    plot: cc.number, building: 'command_center', expected_revision: city.clock.revision});
  assert.equal(c2.status, 200, c2.text);
  city = (await getCity(page, wid)).json;
  assert.ok(city.jobs.some(j => j.plot === cc.number && j.target_level === 2));

  const polaris = await joinWorld(page, 'Polaris', 'Verify Polar');
  const pwid = polaris.world.id;
  const pid = polaris.id;
  const builtPlot = polaris.plots.find(p => p.building && p.level > 0);
  assert.ok(builtPlot, 'Polaris needs a finished building for repair proof');
  sqlPlotCondition(pwid, pid, builtPlot.number, 500);
  city = (await getCity(page, pwid)).json;
  const damaged = city.plots.find(p => p.number === builtPlot.number);
  assert.equal(damaged.condition, 500);
  assert.ok(damaged.repair_quote, 'repair quote after DB condition change');
  const repair = await post(page, `/worlds/${pwid}/city/repair`, {
    plot: builtPlot.number, expected_condition: 500, expected_revision: city.clock.revision});
  assert.equal(repair.status, 200, repair.text);
  city = (await getCity(page, pwid)).json;
  assert.ok(city.jobs.some(j => j.kind === 'repair' && j.plot === builtPlot.number));

  const nextReserve = Math.min(72, polaris.survival.reserve_hours + 1);
  const heat = await post(page, `/worlds/${pwid}/city/survival`, {
    setting: polaris.survival.setting, automation: true, reserve_hours: nextReserve,
    priorities: polaris.survival.priorities});
  assert.equal(heat.status, 200, heat.text);
  city = (await getCity(page, pwid)).json;
  assert.equal(city.survival.reserve_hours, nextReserve);
  console.log('api-verify OK (real API, server GET after each command)');
} finally {
  await browser.close();
  server.httpServer.close();
}