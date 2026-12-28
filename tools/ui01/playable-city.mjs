import {existsSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';

export const cityTrialBuild = process.env.IRONWINTER_CITY_TRIAL_BUILD === '1';
export const previewRoot = cityTrialBuild ? 'output' : 'apps/web';
export const previewOut = cityTrialBuild ? 'ui-03a-dist' : 'dist';

export function ensureNormalDistBuilt() {
  if (cityTrialBuild || existsSync('apps/web/dist/index.html')) return;
  const r = spawnSync('pnpm', ['--dir', 'apps/web', 'build'], {stdio: 'inherit'});
  if (r.status !== 0) process.exit(r.status ?? 1);
}

export async function startWebPreview(port, {proxy, headers} = {}) {
  ensureNormalDistBuilt();
  return createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
    configFile: false, root: previewRoot, build: {outDir: previewOut},
    preview: {
      host: '127.0.0.1', port, strictPort: true,
      proxy: proxy ? {'/api': {target: 'http://127.0.0.1:8193', ws: true}} : undefined,
      headers,
    },
  });
}

export async function ensureModernCityView(page, email) {
  if (!email) return;
  await page.evaluate(em => {
    try { localStorage.setItem(`ironwinter-city-view:${em}`, 'modern'); } catch { /* blocked */ }
  }, email);
  if (await page.locator('.plot-grid').count()) {
    const modern = page.getByRole('button', {name: /New city view|Nowy widok/i});
    if (await modern.count()) await modern.click();
  }
}

export async function openPlayableCity(page, loc, email) {
  if (!cityTrialBuild) await ensureModernCityView(page, email);
  if (cityTrialBuild) {
    if (!await loc('.trial-playable').count()) {
      const entry = page.getByRole('button', {name: /UI-03A/});
      if (await entry.count()) await entry.click();
    }
    await loc('.trial-playable').first().waitFor({timeout: 60000});
  } else {
    await loc('.trial-playable').first().waitFor({timeout: 60000});
  }
  await page.evaluate(() => { const d = document.querySelector('.trial-diagnostics'); if (d) d.open = false; });
}

export async function switchToClassicCity(page, loc) {
  if (cityTrialBuild) await loc('.trial-bar button').last().click();
  else await page.getByRole('button', {name: /Classic city view|Widok klasyczny/i}).click();
  await loc('.plot-grid').waitFor();
}