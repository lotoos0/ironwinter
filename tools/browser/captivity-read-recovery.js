/** Run on a real local captured owner's Commanders screen in English. */
async (page) => {
  const history = page.getByRole('region', { name: 'Your captured commanders', exact: true });
  const pay = history.getByRole('button', { name: 'Pay ransom', exact: true });
  await pay.click({ trial: true });
  const pattern = '**/commanders/captures?direction=owned&*';
  const fail = route => route.abort('failed');
  await page.route(pattern, fail);
  await history.getByRole('alert').waitFor();
  if (!await pay.isDisabled()) throw new Error('Cached capture allowed payment after a failed read');
  await page.unroute(pattern, fail);
  await history.getByRole('button', { name: 'Try again', exact: true }).click();
  await pay.click({ trial: true });
  if (await history.getByRole('alert').count()) throw new Error('Capture read did not recover');
}
