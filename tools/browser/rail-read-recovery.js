async (page) => {
  // Use an English, signed-in railway city on a disposable local runtime.
  // Only transport is interrupted; all successful responses remain real.
  const isTracks = url => /^\/api\/v1\/worlds\/[^/]+\/rail\/tracks$/.test(new URL(url).pathname);
  let aborted = 0;
  const interrupt = route => { aborted++; return route.abort(); };
  await page.route(isTracks, interrupt);
  try {
    const failed = page.waitForEvent('requestfailed', {
      predicate: request => isTracks(request.url()), timeout: 15000,
    });
    // A reload clears the query cache and deterministically makes a fresh read.
    // Do not rely on background refetch timers or tab focus.
    await page.reload();
    await page.getByRole('button', { name: 'Railways', exact: true }).click();
    await failed;
    const alert = page.getByRole('alert').filter({
      hasText: 'The command network is unavailable. Try again shortly.',
    });
    await alert.waitFor({ timeout: 15000 });
    if (await alert.count() !== 1 || aborted < 1) throw new Error('Missing unique failed-track read alert');
    await page.unroute(isTracks, interrupt);
    const recovered = page.waitForResponse(response => isTracks(response.url()) && response.ok());
    await alert.getByRole('button', { name: 'Try again', exact: true }).click();
    const response = await recovered;
    const rows = await response.json();
    if (!Array.isArray(rows)) throw new Error('Real track read did not return a list');
    await alert.waitFor({ state: 'hidden', timeout: 15000 });
    await page.evaluate(result => {
      document.documentElement.dataset.railReadRecovery = JSON.stringify(result);
    }, { status: 'passed', abortedRequests: aborted, recoveredRows: rows.length });
  } finally {
    await page.unroute(isTracks, interrupt);
  }
}
