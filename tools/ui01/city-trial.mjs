// Uses the disposable UI-02 stack only. No account credentials are persisted.
import {chromium,firefox} from 'playwright';
import {createRequire} from 'node:module';
import {randomBytes} from 'node:crypto';
import {mkdirSync,readFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const layout=JSON.parse(readFileSync('apps/web/src/city-trial/anchors.json'));
const dir='output/playwright/ui-03e/';
mkdirSync(dir,{recursive:true});
const server=await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile:false,root:'output',build:{outDir:'ui-03a-dist'},
  preview:{host:'127.0.0.1',port:4188,strictPort:true,
    proxy:{'/api':{target:'http://127.0.0.1:8193',ws:true}},
    headers:{'Content-Security-Policy':"default-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self' ws://127.0.0.1:4188"}
  }
});
// Count actual image body bytes, including zero-body conditional responses.
let requests=[];
server.httpServer.prependListener('request',(req,res)=>{
  if(!/\.(webp|svg)$/.test(req.url))return;
  const active=requests;
  let bytes=0;
  for(const key of ['write','end']){
    const fn=res[key];
    res[key]=function(chunk,...args){
      if(chunk && typeof chunk!=='function')bytes+=Buffer.byteLength(chunk);
      return fn.call(this,chunk,...args);
    };
  }
  res.on('finish',()=>active.push({url:req.url,status:res.statusCode,bytes:res.statusCode===304?0:bytes}));
});
const player='survey'+Date.now()+'@ui03.example.com', password=randomBytes(20).toString('hex');
try{
  for(const [engine,width,height,dpr,lang] of [
    [chromium,1672,941,1,'pl'],[firefox,1920,1080,2,'en'],[chromium,1280,800,1,'en'],[firefox,390,844,2,'pl'],[chromium,390,844,2,'en'],[chromium,768,1024,1,'pl']
  ]){
    const b=await engine.launch(engine===chromium?{channel:'msedge',args:['--no-proxy-server']}:{});
    const p=await b.newPage({viewport:{width,height},deviceScaleFactor:dpr});
    const loc=q=>p.locator(q);
    const id=engine.name()+'-'+width+'-'+lang;
    const posts=[],errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    p.on('request',r=>{if(r.method()==='POST')posts.push(new URL(r.url()).pathname)});
    p.setDefaultTimeout(7500);
    const shot=async label=>{
      await p.locator('.trial img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
      await p.screenshot({path:dir+id+'-'+label+'.png',fullPage:true});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    };
    const first=width===1672;
    try{
      await p.goto('http://127.0.0.1:4188/');
      await loc('.language select').selectOption(lang);
      await loc('[name=email]').fill(player);
      await loc('[name=password]').fill(password);
      if(first){
        const wait=p.waitForResponse(r=>r.url().endsWith('/auth/register'));
        await loc('[value=register]').click();
        assert.equal((await wait).status(),202);
      }
      await loc('[value=login]').click();
      for(const world of first?['Nordhafen','Winterhold']:['Nordhafen']){
        const response=p.waitForResponse(async r=>r.url().endsWith('/city') && r.status()===200 &&
          (await r.json()).world.name===world);
        await loc('.world-card').filter({hasText:world}).locator('button').click();
        if(first){
          await loc('.join-panel input').fill(world+' Station');
          await loc('.join-panel [type=submit]').click();
        }
        await loc('.world-line').filter({hasText:world}).waitFor();
        const city=await (await response).json();
        assert.equal(city.world.name,world);
        const before=posts.length;
        for(const visit of world==='Nordhafen'?['cold','warm']:['switch']){
          if(visit==='warm')await p.reload();
          const entry=p.getByRole('button',{name:/UI-03A/});
          await entry.waitFor();
          requests=[];
          await entry.click();
          await loc('.trial-terrain').waitFor();
          await loc('.trial img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
          assert(await loc('.trial-terrain').evaluate((n,d)=>n.currentSrc.includes('terrain-v2--'+d+'x'),dpr));
          const sum=key=>requests.filter(r=>r.url.includes(key)).reduce((n,r)=>n+r.bytes,0);
          console.log(id,visit,'plate',sum('terrain-v2--'),'sprites',sum('--city--'),'art',sum(''),'304',requests.filter(r=>r.status===304).length);
          if(visit==='cold')assert(sum('terrain-v2--')>0 && sum('--city--')>0 && sum('terrain--')===0 && sum('')<=2*1024*1024);
          if(visit==='warm')assert.equal(sum(''),0);
        }
        const lots=loc('.trial-lot');
        assert.equal(await lots.count(),12);
        assert.equal(await loc('.trial-lot img').count(),12);
        await shot(world+'-study');
        const view=loc('.terrain-controls select:not([name])');
        const plate=loc('[name=plate]');
        await view.selectOption('clean');
        assert.equal(await loc('.trial-board > *').count(),1);
        await shot(world+'-clean');
        if(width>=1672)await loc('.trial-board').screenshot({path:dir+id+'-'+world+'-plate.png'});
        await view.selectOption('registration');
        assert.deepEqual(await loc('.trial-ground text').allTextContents(),layout.plots.map(p=>String(p.number)));
        await shot(world+'-registration');
        if(width>=1672){
          await plate.selectOption('terrain');
          await shot(world+'-v1-registration');
          assert(await loc('.trial-terrain').evaluate(n=>n.currentSrc.includes('terrain--')));
          await plate.selectOption('terrain-v2');
        }
        await loc('[name=rings]').check();
        await shot(world+'-registration-rings');
        await loc('[name=rings]').uncheck();
        await view.selectOption('buildings');
        assert.equal(await loc('.trial-lot img').count(),12);
        const checkGround=async ()=>{
          await loc('.trial-board canvas').evaluateAll(nodes=>Promise.all(nodes.map(()=>new Promise(resolve=>requestAnimationFrame(()=>resolve(true))))));
          const issues=await p.evaluate(layout=>{
            const errors=[];
            for(const canvas of document.querySelectorAll('.trial-board canvas')){
              const layer=canvas.dataset.layer;
              const {data}=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height);
              if(!data.some((v,i)=>i%4===3 && v))errors.push(layer+' is blank');
              for(const {number,x,y} of layout.plots){
                const occupied=document.querySelector('[data-plot="'+number+'"]').dataset.occupied==='true';
                const [w,h]=number===0?layout.generatorFootprint:layout.footprint;
                const extent=occupied ? .26 : .95;
                let pixels=0;
                for(let j=-h/2;j<=h/2;j++)for(let i=-w/2;i<=w/2;i++){
                  if(Math.abs(i)*2/w+Math.abs(j)*2/h>extent)continue;
                  if(data[((y+j)*canvas.width+x+i)*4+3])pixels++;
                }
                if(pixels && (layer==='network'||!occupied))errors.push(layer+' intrudes on '+number);
              }
            }
            return errors;
          },layout);
          assert.deepEqual(issues,[]);
        };
        const compare=async (label)=>{
          await loc('[name=baseline]').click();
          assert.equal(await loc('.trial-board canvas').count(),0);
          await shot(world+'-'+label+'-before');
          for(const [name,layer] of [['contact','shadows'],['network','roads'],['blend','snow']]){
            await loc('[name='+name+']').check();
            assert.equal(await loc('.trial-board canvas').count(),1);
            await shot(world+'-'+label+'-'+layer);
            await loc('[name='+name+']').uncheck();
          }
          await loc('[name=combined]').click();
          assert.deepEqual(await loc('.trial-board canvas').evaluateAll(nodes=>nodes.map(c=>c.dataset.layer)),['network','blend','contact']);
          await shot(world+'-'+label+'-after');
          await checkGround();
        };
        const ringsCompositions=async ()=>{
          await view.selectOption('buildings');
          await loc('[name=combined]').click();
          for(const id of ['full','batch1','batch2']){
            await loc('[name=study]').selectOption(id);
            for(const on of [false,true]){
              await loc('[name=rings]').setChecked(on);
              assert.equal(await loc('.trial-rings ellipse').count(),on?3:0);
              assert.equal(await loc('.trial-lot img').count(),12);
              await checkGround();
            }
          }
        };
        if(first && world==='Nordhafen')await compare('original');
        await shot(world+'-buildings');
        if(width>=1672){
          await plate.selectOption('terrain');
          await shot(world+'-v1-buildings');
          await plate.selectOption('terrain-v2');
        }
        await loc('[name=rings]').check();
        assert.equal(await loc('.trial-rings ellipse').count(),3);
        await shot(world+'-rings');
        await loc('[name=roads]').check();
        assert.equal(await loc('.trial-roads line').count(),8);
        await loc('[name=rings]').uncheck();
        assert.equal(await loc('.trial-rings').count(),0);
        await shot(world+'-roads');
        await loc('[name=fallback]').check();
        assert.equal(await loc('.trial-terrain').count(),0);
        await loc('[name=fallback]').uncheck();
        await loc('[name=roads]').uncheck();
        await loc('[name=rings]').uncheck();
        await view.selectOption('interactive');
        if(width===390){
          await loc('.trial-jump').selectOption('10');
          assert(await loc('.trial-viewport').evaluate(n=>n.scrollLeft>300));
          await loc('.trial-jump').selectOption('9');
          assert.equal(await loc('.trial-viewport').evaluate(n=>n.scrollLeft),0);
        }
        const bad=await p.evaluate(layout=>{
          const board=document.querySelector('.trial-board').getBoundingClientRect();
          return layout.plots.filter(({number,x,y})=>{
            const lot=document.querySelector('[data-plot="'+number+'"]');
            const r=lot.getBoundingClientRect();
            const dx=(r.left+r.width/2-board.left)/board.width*1200-x;
            const dy=(r.top+r.height/2-board.top)/board.height*790-y;
            return Math.max(Math.abs(dx),Math.abs(dy))>.1 || +getComputedStyle(lot).getPropertyValue('--depth')!==y;
          });
        },layout);
        assert.deepEqual(bad,[]);
        if(width>=1672){
          // The generator and HQ image rectangles intersect. The front layer wins,
          // while the rear lot's numbered control stays selectable above both.
          const hit=await p.evaluate(()=>{
            const rect=n=>document.querySelector('[data-plot="'+n+'"] img').getBoundingClientRect();
            const a=rect(0),b=rect(1);
            const x=(Math.max(a.left,b.left)+Math.min(a.right,b.right))/2;
            const y=(Math.max(a.top,b.top)+Math.min(a.bottom,b.bottom))/2;
            return document.elementsFromPoint(x,y).filter(e=>e.matches('.trial-lot img')).map(e=>e.dataset.building);
          });
          assert.deepEqual(hit,['generator','command_center']);
        }
        for(const a of layout.plots){
          const button=loc('[data-plot="'+a.number+'"]');
          if(width===390)await loc('.trial-jump').selectOption(String(a.number));
          await button.locator('.trial-pin').click();
          assert.equal(await button.getAttribute('aria-pressed'),'true');
          assert.equal(await loc('.trial aside .eyebrow').innerText().then(s=>parseInt(s)),a.number+1);
          if(a.number>=9){
            const name=await button.locator('img').getAttribute('data-building');
            await loc('aside [data-building="'+name+'"]').waitFor();
            await shot(world+'-'+name);
          }
        }
        const study=loc('[name=study]');
        const names='heating_station housing barracks vehicle_factory artillery_foundry airfield fortification anti_air_battery bunker research_institute trading_post railway_station'.split(' ');
        for(const batch of ['batch1','batch2']){
          await study.selectOption(batch);
          if(first && world==='Nordhafen')await compare(batch);
          await shot(world+'-'+batch);
          assert.equal(await loc('.trial-lot img').count(),12);
          for(const img of (await loc('.trial-lot img').all()).slice(2)){
            const key=await img.getAttribute('data-building');
            await img.click();
            await loc('aside [data-building="'+key+'"]').waitFor();
            assert(!/buildings\.|buildingDescriptions\./.test(await loc('.trial aside').innerText()));
          }
        }
        if(first && world==='Nordhafen'){
          await ringsCompositions();
          await view.selectOption('interactive');
          await loc('[name=combined]').click();
          await loc('[name=rings]').uncheck();
          await loc('[data-plot="5"] .trial-pin').click();
          assert(await loc('[data-plot="5"]').evaluate(l=>{
            const img=l.querySelector('img');
            return l.getAttribute('aria-pressed')==='true'
              && img && getComputedStyle(img).filter.includes('brightness');
          }));
          await loc('[name=rings]').check();
          assert.equal(await loc('.trial-rings ellipse').count(),3);
          assert(await loc('[data-plot="5"]').evaluate(l=>l.getAttribute('aria-pressed')==='true'));
          await loc('[name=rings]').uncheck();
        }
        const sweep=first && world==='Nordhafen'?names:[];
        for(const name of ['warehouse','power_plant','guard_tower',...sweep]){
          await study.selectOption(name);
          const copies=loc('.trial-lot img[data-building="'+name+'"]');
          assert.equal(await copies.count(),10);
          await copies.evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
          assert(await copies.evaluateAll(nodes=>{
            const b=document.querySelector('.trial-board').getBoundingClientRect();
            return nodes.every(img=>{
              const r=img.getBoundingClientRect();
              return r.top>=b.top && r.bottom<=b.bottom && r.left>=b.left && r.right<=b.right;
            });
          }));
          if(width>=1672)await shot(world+'-'+name+'-sweep');
          for(const a of layout.plots.slice(2)){
            const button=loc('[data-plot="'+a.number+'"]');
            await button.locator('img').click();
            assert.equal(await button.getAttribute('aria-pressed'),'true');
            assert(!/buildings\.|buildingDescriptions\./.test(await loc('.trial aside').innerText()));
          }
        }
        await study.selectOption('original');
        if(first)await checkGround();
        for(const n of [9,10]){
          await loc('[data-plot="'+n+'"] .trial-pin').click();
          await shot(world+'-'+(n===9?'empty':'locked'));
        }
        await loc('[data-building=steelworks]').first().click();
        await loc('aside [data-building=steelworks]').waitFor();
        await shot(world+'-steelworks');
        await loc('.trial-bar [aria-pressed=false]').click();
        for(const plot of city.plots){
          const button=loc('[data-plot="'+plot.number+'"]');
          assert.equal(await button.getAttribute('data-locked'),String(!plot.unlocked));
          assert.equal(await button.locator('img').count(),Number(!!plot.building));
        }
        await lots.last().focus();
        await p.keyboard.press('Enter');
        assert.equal(await lots.last().getAttribute('aria-pressed'),'true');
        await shot(world+'-live');
        await loc('.trial-bar button').last().click();
        await loc('.plot-grid').waitFor();
        assert.equal(await loc('.plot-grid button').count(),12);
        assert.equal(posts.length,before);
        console.log(id,world,'passed');
        if(first && world==='Nordhafen')await loc('#destinations button').first().click();
      }
      await loc('.identity button').click();
      await loc('[name=email]').waitFor();
      assert.deepEqual(errors,[]);
    }catch(error){await p.screenshot({path:dir+'failure.png'}); throw error}
    finally{await b.close()}
  }
}finally{server.httpServer.close()}
