async(page)=>{
  // English source-enabled world, known contact selected, no pending proposal.
  const panel=page.getByRole('region',{name:'Negotiations',exact:true});
  const send=panel.getByRole('button',{name:'Send proposal',exact:true});
  await send.click({trial:true});
  const matches=url=>{const u=new URL(url);return u.pathname.endsWith('/diplomacy/relations')&&u.searchParams.has('other_city_id');};
  let aborted=0;
  const interrupt=route=>{aborted++;return route.abort();};
  const error=panel.getByRole('alert');
  await page.route(matches,interrupt);
  try{
    await error.waitFor({timeout:20000});
    if(aborted<1)throw Error('Diplomatic detail transport was not interrupted');
    if(await send.count()&&!await send.isDisabled())throw Error('Cached relation allowed a command after read failure');
    await page.unroute(matches,interrupt);
    const response=page.waitForResponse(r=>matches(r.url())&&r.ok());
    await error.getByRole('button',{name:'Try again',exact:true}).click();
    const rows=await(await response).json();
    if(rows.length!==1)throw Error('Selected relation missing after retry');
    await error.waitFor({state:'hidden'});
    await send.click({trial:true});
    await page.evaluate(value=>document.documentElement.dataset.diplomacyReadRecovery=JSON.stringify(value),{status:'passed',abortedReads:aborted});
  }finally{await page.unroute(matches,interrupt);}
}
