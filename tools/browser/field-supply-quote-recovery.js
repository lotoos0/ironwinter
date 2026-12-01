async(page)=>{
  // English, open field-supply form, real stationed courier already selected.
  // The target world clock must not advance during the transport-fault check.
  const form=page.getByRole('region',{name:'Field supply delivery',exact:true});
  const isQuote=url=>new URL(url).pathname.endsWith('/missions/supply-quote');
  let aborted=0;
  const interrupt=route=>{aborted++;return route.abort();};
  const error=form.getByRole('alert').filter({hasText:'The command network is unavailable. Try again shortly.'});
  await page.route(isQuote,interrupt);
  try{
    // A changed, still-valid milli quantity produces an uncached real read.
    const food=form.getByRole('textbox',{name:'Load for recipient: Food',exact:true});
    await food.fill(await food.inputValue()==='1.001'?'1.002':'1.001');
    await error.waitFor({timeout:15000});
    if(aborted<1)throw new Error('Supply quote transport was not interrupted');
    const dispatch=form.getByRole('button',{name:'Dispatch supply courier',exact:true});
    // Failed initial reads may render no quote/dispatch control at all.
    if(await dispatch.count()&&!await dispatch.isDisabled()){
      throw new Error('Supply dispatch remained enabled after failed read');
    }
    await page.unroute(isQuote,interrupt);
    const response=page.waitForResponse(r=>isQuote(r.url())&&r.ok());
    await error.getByRole('button',{name:'Try again',exact:true}).click();
    const quote=await(await response).json();
    await error.waitFor({state:'hidden'});
    await form.getByRole('button',{name:'Dispatch supply courier',exact:true}).waitFor();
    if(quote.goods_milli.food<1||quote.meeting_us<1)throw new Error('Missing actual recovered meeting');
    await page.evaluate(value=>document.documentElement.dataset.fieldSupplyQuoteRecovery=JSON.stringify(value),
      {status:'passed',abortedReads:aborted});
  }finally{
    await page.unroute(isQuote,interrupt);
  }
}
