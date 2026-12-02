async(page)=>{
  // English source-enabled test world, fixed clock, valid foreign quote open.
  const section=page.getByRole('region',{name:'Supply another player',exact:true});
  const form=section.getByRole('region',{name:'Field supply delivery',exact:true});
  if((await form.innerText()).includes('Only your own armies can receive supplies here.'))
    throw Error('Authorized foreign delivery still describes owner-only rules');
  const dispatch=form.getByRole('button',{name:'Dispatch supply courier',exact:true});
  await dispatch.click({trial:true});
  const matches=url=>new URL(url).pathname.endsWith('/supply/recipients');
  let aborted=0;
  const interrupt=route=>{aborted++;return route.abort();};
  const error=section.getByRole('alert').filter({hasText:'The command network is unavailable. Try again shortly.'});
  await page.route(matches,interrupt);
  try{
    await error.waitFor({timeout:20000});
    if(aborted<1)throw Error('Recipient transport was not interrupted');
    if(await dispatch.count()&&!await dispatch.isDisabled())
      throw Error('Cached foreign quote allowed dispatch after recipient read failure');
    await page.unroute(matches,interrupt);
    const response=page.waitForResponse(r=>matches(r.url())&&r.ok());
    await error.getByRole('button',{name:'Try again',exact:true}).click();
    const recipients=await(await response).json();
    if(!recipients.length)throw Error('Missing actual authorized recipient after recovery');
    await error.waitFor({state:'hidden'});
    await dispatch.click({trial:true});
    await page.evaluate(value=>document.documentElement.dataset.friendlySupplyReadRecovery=JSON.stringify(value),
      {status:'passed',abortedReads:aborted});
  }finally{
    await page.unroute(matches,interrupt);
  }
}
