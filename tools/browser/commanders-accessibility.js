/** Run on the authenticated Commanders screen; preserves actual server data. */
async (page) => {
  if (await page.getByRole('main').count() !== 1) throw new Error('Commanders must use the application main landmark');
  for (const language of ['pl', 'en']) {
    await page.getByRole('combobox', { name: /^(Język|Language)$/ }).selectOption(language);
    await page.getByRole('heading', { name: language === 'pl' ? 'Niewola' : 'Captivity', exact: true }).waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) throw new Error('Commanders mobile horizontal overflow');
  }
}
