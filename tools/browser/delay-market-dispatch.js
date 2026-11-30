/** Playwright CLI regression: a real prepared convoy in a disposable development world. */
async (page) => {
  await page.bringToFront();
  let committed = false;
  let quotes = 0;
  const countQuote = request => {
    if (committed && request.url().includes('/market/shipment-quote?')) quotes++;
  };
  page.on('request', countQuote);
  await page.evaluate(() => delete document.documentElement.dataset.marketDispatchRegression);
  await page.route('**/api/v1/worlds/*/market/dispatch', async route => {
    try {
      const response = await route.fetch();
      if (response.status() !== 200) throw new Error('Expected a real successful convoy dispatch');
      committed = true;
      // Exceed the quote's 10-second polling interval but stay within the HTTP timeout.
      await page.waitForTimeout(11000);
      await route.fulfill({ response });
      // Also cover the game-query invalidation immediately after command success.
      await page.waitForTimeout(1000);
      const result = { status: quotes === 0 ? 'passed' : 'failed', quotesAfterCommit: quotes };
      await page.evaluate(value => {
        document.documentElement.dataset.marketDispatchRegression = JSON.stringify(value);
      }, result);
    } catch (error) {
      await page.evaluate(message => {
        document.documentElement.dataset.marketDispatchRegression = JSON.stringify({ status: 'failed', message });
      }, String(error));
      throw error;
    } finally {
      page.off('request', countQuote);
    }
  }, { times: 1 });
  return 'Real dispatch latency regression armed; click dispatch and accept its confirmation once';
}
