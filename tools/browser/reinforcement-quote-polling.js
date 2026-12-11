// Playwright CLI run-code --filename tools/browser/reinforcement-quote-polling.js
// Prerequisite: a real eligible support quote is open in the authenticated UI.
async page => {
  const quotes = [];
  const collect = response => {
    if(response.url().includes('/missions/reinforcement-quote?')) quotes.push(response.status());
  };
  page.on('response', collect);
  try {
    for(let i=0; i<6; i++) await page.waitForResponse(response =>
      new URL(response.url()).pathname.endsWith('/city') && response.status() === 200);
  } finally {
    page.off('response', collect);
  }
  if(quotes.length > 3 || quotes.some(status => status !== 200))
    throw Error(`City polling retriggered support quotes: ${JSON.stringify(quotes)}`);
  if(!quotes.length) throw Error('A real active quote must refresh during this check');
  return {cityRefreshes:6,quoteRefreshes:quotes.length,quoteStatuses:quotes};
}
