// After catalog-rejection.js, replace the isolated override with v29 without reloading.
async page => {
  const name = await page.getByRole('textbox', { name: 'Server name' }).inputValue();
  if (!name.startsWith('Catalog recovery ') ||
      await page.getByRole('combobox', { name: 'Server type' }).inputValue() !== 'development' ||
      await page.getByRole('combobox', { name: 'Versioned game rules' }).inputValue() !== 'support-1')
    throw Error('Expected the original development form');
  const pending = page.waitForResponse(r => r.url().endsWith('/api/v1/admin/worlds') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Create server', exact: true }).click();
  const result = await pending;
  if (result.status() !== 201) throw Error('Creation failed: ' + result.status());
  const world = (await result.json()).result.world;
  if (world.name !== name || world.mode !== 'development' ||
      world.catalog_id !== '51a14414d5d69421bf110ff14510f87a474c051ec1f757763b2bf7988626160c')
    throw Error('Unexpected world binding');
  await page.getByRole('heading', { name, exact: true }).waitFor();
  await page.getByRole('status').filter({ hasText: 'Could not load the selected rules' }).waitFor({ state: 'hidden' });
  return world.id;
}
