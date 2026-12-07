async(page)=>{
  // English source-enabled test world, fixed clock, valid army and target selected.
  const form=page.getByRole('region',{name:'Physical city attacks',exact:true});
  const dispatch=form.getByRole('button',{name:'Dispatch city attack',exact:true});
  await dispatch.click({trial:true});
  const isQuote=url=>new URL(url).pathname.endsWith('/missions/city-attack-quote');
  let aborted=0;
  const interrupt=route=>{aborted++;return route.abort();};
  const error=form.getByRole('alert').filter({hasText:'The command network is unavailable. Try again shortly.'});
  await page.route(isQuote,interrupt);
  try{
    // Fail actual polling after a successful quote is already cached.
    await error.waitFor({timeout:15000});
    if(aborted<1||!await dispatch.isDisabled())throw Error('Cached city quote bypassed failed read');
    await page.unroute(isQuote,interrupt);
    const response=page.waitForResponse(r=>isQuote(r.url())&&r.ok());
    await error.getByRole('button',{name:'Try again',exact:true}).click();
    const quote=await(await response).json();
    await error.waitFor({state:'hidden'});
    await dispatch.click({trial:true});
    if(!quote.target_city_id||!Number.isInteger(quote.pair_revision)||!Number.isInteger(quote.world_revision)){
      throw Error('Recovered quote lacks actual target/revisions');
    }
    await page.evaluate(value=>document.documentElement.dataset.cityAttackQuoteRecovery=JSON.stringify(value),
      {status:'passed',abortedReads:aborted,pairRevision:quote.pair_revision,worldRevision:quote.world_revision});
  }finally{
    await page.unroute(isQuote,interrupt);
  }
}
