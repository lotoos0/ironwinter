async(page)=>{
  // Signed-in English diplomacy-enabled city on a disposable local runtime.
  const isModule=url=>{
    const path=new URL(url).pathname;
    return path.endsWith('/src/game/Diplomacy.tsx')||/\/assets\/Diplomacy-[^/]+\.js$/.test(path);
  };
  let aborted=0;
  const interrupt=route=>{aborted++;return route.abort();};
  const error=page.getByRole('alert').filter({hasText:'Diplomacy could not be loaded.'});
  await page.route(isModule,interrupt);
  try{
    await page.reload();
    await page.getByRole('button',{name:'Diplomacy',exact:true}).click();
    await error.waitFor({timeout:15000});
    if(aborted<1)throw Error('Diplomacy module transport was not interrupted');
    await page.getByRole('button',{name:'City',exact:true}).click();
    const heading=page.getByRole('heading',{level:1});
    await heading.waitFor();
    if(await heading.innerText()==='Diplomacy')throw Error('Other command screens unavailable');
    await page.getByRole('button',{name:'Diplomacy',exact:true}).click();
    await error.waitFor();
    await page.unroute(isModule,interrupt);
    await error.getByRole('button',{name:'Reload game',exact:true}).click();
    const response=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/diplomacy/protection')&&r.ok());
    await page.getByRole('button',{name:'Diplomacy',exact:true}).click();
    const protection=await(await response).json();
    await page.getByRole('heading',{name:'Diplomacy',exact:true}).waitFor();
    await error.waitFor({state:'hidden'});
    if(!protection.available)throw Error('Missing real protection read after reload');
    await page.evaluate(value=>document.documentElement.dataset.diplomacyLazyRecovery=JSON.stringify(value),
      {status:'passed',abortedModules:aborted});
  }finally{await page.unroute(isModule,interrupt);}
}
