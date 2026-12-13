// Start on the Polish GM page of a disposable test instance with a v28 override.
async page => {
  const name = 'Catalog recovery ' + Date.now();
  await page.getByRole('textbox', { name: 'Nazwa serwera' }).fill(name);
  await page.getByRole('combobox', { name: 'Typ serwera' }).selectOption('development');
  await page.getByRole('combobox', { name: 'Wersja zasad gry' }).selectOption('support-1');
  await page.getByRole('textbox', { name: /Powód do audytu/ }).fill('Verify source mismatch recovery');
  const pending = page.waitForResponse(r => r.url().endsWith('/api/v1/admin/worlds') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Utwórz serwer', exact: true }).click();
  const result = await pending;
  if (result.status() !== 409 || (await result.json()).detail !== 'catalog_unavailable')
    throw Error('Expected catalog rejection');
  await page.getByRole('status').filter({ hasText: 'Nie udało się wczytać wybranych zasad' }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('combobox', { name: 'Język' }).selectOption('en');
  await page.getByRole('status').filter({ hasText: 'Could not load the selected rules' }).waitFor();
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) throw Error('Mobile overflow');
  if (await page.getByRole('textbox', { name: 'Server name' }).inputValue() !== name)
    throw Error('Lost rejected form');
  return name;
}
