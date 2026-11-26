/** Playwright CLI fault injection: use only a disposable local development city. */
async (page) => {
  let attempts = 0;
  await page.route('**/api/v1/worlds/*/city/construction', async route => {
    attempts++;
    if (attempts === 1) {
      const response = await route.fetch();
      if (response.status() !== 200) throw new Error('Expected a committed real construction order');
      // Commit real game state, then lose only the HTTP response.
      await route.abort('failed');
    } else if (attempts === 2) {
      await route.abort('failed');
    } else {
      await route.continue();
    }
  });
  return 'Post-commit transport fault armed; no mocked game state';
}
