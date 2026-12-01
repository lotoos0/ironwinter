async (page) => {
  // EN ordinary rail account, cached rail screen and an active outgoing grant.
  // Start on another game page. Delay only the real overview response.
  const isOverview = url => /^\/api\/v1\/worlds\/[^/]+\/rail$/.test(new URL(url).pathname);
  const pending = [];
  const delay = async route => {
    const task = (async () => {
      const response = await route.fetch();
      await new Promise(resolve => setTimeout(resolve, 3000));
      await route.fulfill({ response });
    })();
    pending.push(task);
    await task;
  };
  await page.route(isOverview, delay);
  try {
    const requested = page.waitForRequest(request => isOverview(request.url()), { timeout: 15000 });
    await page.getByRole('button', { name: 'Railways', exact: true }).click();
    await requested;
    const revoke = page.getByRole('button', { name: 'Revoke access', exact: true }).first();
    await revoke.waitFor();
    if (!await revoke.isDisabled()) throw new Error('Cached rail command enabled during overview refresh');
    await Promise.all(pending);
    await page.waitForFunction(() => [...document.querySelectorAll('button')]
      .some(b => b.textContent === 'Revoke access' && !b.disabled));
    await page.evaluate(() => { document.documentElement.dataset.railRefreshControls = 'passed'; });
  } finally {
    try { await Promise.all(pending); }
    finally { await page.unroute(isOverview, delay); }
  }
}
