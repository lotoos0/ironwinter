async (page) => {
  // Signed-in English rail-enabled city, on a disposable local runtime.
  const isModule = url => {
    const path = new URL(url).pathname;
    return path.endsWith('/src/game/Rail.tsx') || /\/assets\/Rail-[^/]+\.js$/.test(path);
  };
  let aborted = 0;
  const interrupt = route => { aborted++; return route.abort(); };
  const error = page.getByRole('alert').filter({ hasText: 'The railway screen could not load.' });
  await page.route(isModule, interrupt);
  try {
    await page.reload();
    await page.getByRole('button', { name: 'Railways', exact: true }).click();
    await error.waitFor({ timeout: 15000 });
    if (aborted < 1) throw new Error('Rail module transport was not interrupted');
    await page.getByRole('button', { name: 'City', exact: true }).click();
    const heading = page.getByRole('heading', { level: 1 });
    await heading.waitFor();
    if (await heading.innerText() === 'Railways') throw new Error('Other command screens did not remain available');
    await page.getByRole('button', { name: 'Railways', exact: true }).click();
    await error.waitFor();
    await page.unroute(isModule, interrupt);
    await error.getByRole('button', { name: 'Reload game', exact: true }).click();
    const response = page.waitForResponse(r => /\/api\/v1\/worlds\/[^/]+\/rail$/.test(new URL(r.url()).pathname) && r.ok());
    await page.getByRole('button', { name: 'Railways', exact: true }).click();
    const overview = await (await response).json();
    await page.getByRole('heading', { name: 'Railways', exact: true }).waitFor();
    await error.waitFor({ state: 'hidden' });
    if (overview.rules.facility !== 'railway_station') throw new Error('Missing real railway overview after reload');
    await page.evaluate(result => {
      document.documentElement.dataset.railLazyRecovery = JSON.stringify(result);
    }, { status: 'passed', abortedModules: aborted });
  } finally {
    await page.unroute(isModule, interrupt);
  }
}
