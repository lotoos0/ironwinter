// Isolated UI-02 acceptance server only. Creates an ordinary player and two cities.
import {chromium,firefox} from 'playwright';
import {createRequire} from 'node:module';
import {randomBytes} from 'node:crypto';
import {mkdirSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const dir='output/playwright/ui-02/';
mkdirSync(dir,{recursive:true});
const server=await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile:false,root:'apps/web',preview:{host:'127.0.0.1',port:4188,strictPort:true,
    proxy:{'/api':{target:'http://127.0.0.1:8193',ws:true}},
    headers:{'Content-Security-Policy':"default-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self' ws://127.0.0.1:4188"}
  }
});
const url='http://127.0.0.1:4188/';
const metrics=[];
let transfers=[];
server.httpServer.prependListener('request',(req,res)=>{
  if(!req.url.startsWith('/assets/'))return;
  const record=transfers;
  let bytes=0;
  for(const key of ['write','end']){
    const fn=res[key];
    res[key]=function(chunk,...args){
      if(chunk && typeof chunk!=='function')bytes+=Buffer.byteLength(chunk);
      return fn.call(this,chunk,...args);
    };
  }
  res.on('finish',()=>record.push({url:req.url,bytes:res.statusCode===304?0:bytes}));
});
const player='engineer'+Date.now()+'@ui02.example.com';
const secret=randomBytes(20).toString('hex');
try{
  for(const [engine,width,height,dpr,lang] of [
    [chromium,1440,900,1,'pl'],[firefox,390,844,2,'en'],[chromium,768,1024,2,'pl'],
    [chromium,390,844,2,'pl'],[firefox,1440,900,1,'en'],[chromium,1672,941,2,'en'],
    [chromium,1280,720,1,'pl'],[chromium,320,720,2,'en']
  ]){
    const b=await engine.launch(engine===chromium?{channel:'msedge',args:['--no-proxy-server']}:{});
    const options={viewport:{width,height},deviceScaleFactor:dpr};
    const p=await b.newPage(options);
    const id=engine.name()+'-'+width+'-'+lang;
    const loc=q=>p.locator(q);
    const shot=async label=>{
      await p.screenshot({path:dir+id+'-'+label+'.png'});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'overflow '+label);
    };
    const calls=[],errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    p.on('request',r=>{if(r.method()==='POST')calls.push(new URL(r.url()).pathname)});
    p.on('response',r=>{if(r.status()>=400 && !r.url().endsWith('/auth/session')) console.log(r.status(),new URL(r.url()).pathname)});
    p.setDefaultTimeout(9000);
    const menu=async index=>{
      if(width<=1000 && !await loc('#destinations').isVisible())await loc('.rail-toggle').click();
      await loc('#destinations button').nth(index).click();
    };
    const login=async(email,password,register=false)=>{
      await loc('[name=email]').fill(email);
      await loc('[name=password]').fill(password);
      if(register){
        const wait=p.waitForResponse(r=>r.url().endsWith('/auth/register'));
        await loc('[value=register]').click();
        assert.equal((await wait).status(),202);
      }
      await loc('[value=login]').click();
      await loc('.server-lobby').waitFor();
    };
    const enter=async(name,create=false)=>{
      const card=loc('.world-card').filter({hasText:name});
      await card.locator('button').click();
      if(create){
        await loc('.join-panel input').fill(name+' Station');
        await loc('.join-panel select').selectOption('iron_rail');
        await loc('.join-panel [type=submit]').waitFor();
        if(name==='Nordhafen')await shot('factions');
        await loc('.join-panel [type=submit]').click();
      }
      await loc('.world-line').filter({hasText:name}).waitFor();
      await loc('.city-heading').waitFor();
    };
    try{
      console.log(id);
      await p.goto(url);
      await loc('.language select').selectOption(lang);
      await loc('[value=login]:enabled').waitFor();
      await shot('entry');
      const entryArt=transfers.filter(r=>/\.(webp|svg)$/.test(r.url)).reduce((sum,r)=>sum+r.bytes,0);
      transfers=[];
      const first=metrics.length===0;
      await login(player,secret,first);
      await loc('.world-card').first().waitFor();
      await shot('worlds');
      if(!first){
        await loc('.world-card').filter({hasText:'Polaris'}).locator('button').click();
        await loc('.join-panel select').selectOption('foundry');
        await loc('.join-panel [type=submit]:enabled').waitFor();
        await shot('factions');
        await loc('.join-panel button[type=button]').click();
      }
      await loc('.server-lobby button[aria-expanded]').click();
      await loc('.server-lobby button[aria-expanded]').click();
      if(first){await enter('Winterhold',true);assert.equal(await loc('.hud small').count(),0);await menu(0)}
      await enter('Nordhafen',first);
      await loc('[data-icon=quests]').waitFor({state:'attached'});
      assert.equal(await loc('#destinations button').count(),13);
      await shot('city');
      const storageState=await p.context().storageState();
      const cold=await b.newPage({...options,storageState});
      transfers=[];
      const response=cold.waitForResponse(r=>r.url().endsWith('/city'));
      await cold.goto(url,{waitUntil:'domcontentloaded'});
      const city=await (await response).json();
      assert(city.world.catalog_id.startsWith('f865ea36'));
      await cold.waitForSelector('.hud strong',{timeout:9000});
      const ready=await cold.evaluate(()=>performance.now());
      const shown=await cold.locator('.hud strong').allTextContents();
      const format=n=>new Intl.NumberFormat(lang,{maximumFractionDigits:3}).format(n/city.quantity_scale);
      assert.deepEqual(shown,Object.values(city.balances).map(format));
      const rates=await cold.locator('.hud small').allTextContents();
      assert(Object.keys(city.balances).every((k,i)=>rates[i].includes(format(city.survival.resources[k].net_per_hour))));
      for(const visit of ['cold','warm']){
        if(visit==='warm'){transfers=[];await cold.reload()}
        await cold.waitForSelector('.city-heading');
        await cold.waitForSelector('[data-icon=quests]',{state:'attached',timeout:9000});
        await cold.evaluate(()=>Promise.all(Array.from(document.images,img=>img.decode())));
        await cold.waitForFunction(min=>performance.getEntriesByType('resource').filter(e=>e.name.includes('.webp')).length>=min,
          width<=1000?11:13,{timeout:6000});
        const result=await cold.evaluate(()=>{
          const files=performance.getEntriesByType('resource').filter(e=>e.name.includes('/assets/'));
          const art=files.filter(e=>/\.(webp|svg)$/.test(e.name));
          const sum=list=>list.reduce((n,e)=>n+e.encodedBodySize,0);
          return {art:sum(art),staticBytes:sum(files),load:Math.round(performance.getEntriesByType('navigation')[0].loadEventEnd),
            fcp:performance.getEntriesByName('first-contentful-paint')[0]?.startTime};
        });
        const artBody=transfers.filter(r=>/\.(webp|svg)$/.test(r.url)).reduce((sum,r)=>sum+r.bytes,0);
        const staticBody=transfers.reduce((sum,r)=>sum+r.bytes,0);
        assert(artBody<=(dpr===1?300:380)*1024);
        metrics.push({id,visit,...result,artBody,staticBody,entryArt:visit==='cold'?entryArt:undefined,ready:visit==='cold'?Math.round(ready):undefined});
        console.log(visit,result.art,result.load,Math.round(ready));
      }
      await cold.close();
      if(width<=1000){
        await loc('.rail-toggle').focus();
        await p.keyboard.press('Enter');
        await shot('menu');
        await p.keyboard.press('Tab');
        await p.keyboard.press('Escape');
        assert.equal(await loc('.rail-toggle').getAttribute('aria-expanded'),'false');
        await loc('.hud').focus();
        await p.keyboard.press('End');
      }
      const before=calls.length;
      for(const index of [2,3,4,5,6,7,8,9,10,11,12]){
        await menu(index);
        if(index===8)await loc('.map-layout').waitFor();
        if(index<11)await loc('.workspace h1').first().waitFor();
        else await loc(index===11?'#survival-heading:focus':'#quest-heading:focus').waitFor();
      }
      assert.equal(calls.length,before);
      if(first){
        await p.route('**/city',r=>r.abort(),{times:1});
        await loc('.world-line [role=alert]').waitFor();
        await loc('.world-line [role=alert]').waitFor({state:'detached'});
        assert.equal(calls.length,before);
      }
      await menu(0);
      await enter('Winterhold');
      assert.equal(await loc('#destinations button').count(),2);
      await menu(0);
      await enter('Nordhafen');
      await loc('.identity button').click();
      await loc('[name=email]').waitFor();
      if(process.env.UI02_OPERATOR_PASSWORD && (first || width===390 && lang==='en')){
        await login('operator@ui02.example.com',process.env.UI02_OPERATOR_PASSWORD);
        await menu(-1);
        await loc('.admin-grid').waitFor();
        await shot('gm');
        await loc('.identity button').click();
      }
      assert.deepEqual(errors,[]);
    }catch(error){
      await p.screenshot({path:dir+'failure.png'});
      console.log(await loc('#destinations button').allTextContents(),errors);
      throw error;
    }finally{await b.close();transfers=[]}
  }
  writeFileSync(dir+'timings.json',JSON.stringify(metrics,null,2));
}finally{server.httpServer.close()}
