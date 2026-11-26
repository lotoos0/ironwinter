async (page) => {
  await page.unroute('**/api/v1/worlds/*/city/construction');
  return 'Real transport restored';
}
