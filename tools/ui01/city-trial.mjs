// Uses the disposable UI-02 stack only. No account credentials are persisted.
import {chromium,firefox} from 'playwright';
import {createRequire} from 'node:module';
import {randomBytes} from 'node:crypto';
import {mkdirSync,readFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const layout=JSON.parse(readFileSync('apps/web/src/city-trial/anchors.json'));
const paths=JSON.parse(readFileSync('apps/web/src/city-trial/paths.json'));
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
          await p.waitForFunction(()=>[...document.querySelectorAll('.trial-board canvas')].every(c=>c.dataset.ready==='1'));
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
        const checkApproaches=async ()=>{
          await p.locator('.trial-lot img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
          await p.waitForFunction(()=>{
            const canvas=document.querySelector('canvas[data-layer=network]');
            return !!canvas && (canvas.dataset.ready===undefined || canvas.dataset.ready==='1');
          });
          const gaps=await p.evaluate(async ({layout,paths})=>{
            const canvas=document.querySelector('canvas[data-layer=network]');
            const blend=document.querySelector('canvas[data-layer=blend]');
            const {data}=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height);
            const snow=blend.getContext('2d').getImageData(0,0,blend.width,blend.height).data;
            const road=(x,y)=>{
              x=Math.round(x); y=Math.round(y);
              if(x<1||y<1||x>=canvas.width-1||y>=canvas.height-1)return 0;
              // Blend snow is painted over the track; a buried pixel is not a visible road.
              if(snow[(y*canvas.width+x)*4+3]>=180)return 0;
              return data[(y*canvas.width+x)*4+3];
            };
            const node=n=>{
              if(typeof n==='string')return paths.junctions[n];
              if(typeof n!=='number')return n;
              const plot=layout.plots.find(p=>p.number===n);
              return [plot.x,plot.y];
            };
            const board=document.querySelector('.trial-board').getBoundingClientRect();
            const scale=canvas.width/board.width;
            const issues=[];
            for(const plot of layout.plots){
              const img=document.querySelector('[data-plot="'+plot.number+'"] img');
              if(!img){issues.push('plot '+plot.number+' has no building'); continue}
              const route=paths.routes.slice(2).find(r=>r.at(-1)===plot.number);
              if(!route){issues.push('plot '+(plot.number+1)+' has no access route'); continue}
              const line=route.map(node);
              const rect=img.getBoundingClientRect();
              const left=(rect.left-board.left)*scale, top=(rect.top-board.top)*scale;
              const bitmap=await createImageBitmap(img);
              const sample=document.createElement('canvas');
              sample.width=bitmap.width; sample.height=bitmap.height;
              const g=sample.getContext('2d'); g.drawImage(bitmap,0,0);
              const px=g.getImageData(0,0,sample.width,sample.height).data;
              const opaque=(x,y)=>{
                const u=Math.floor((x-left)/ (rect.width*scale) *sample.width);
                const v=Math.floor((y-top)/ (rect.height*scale) *sample.height);
                if(u<0||v<0||u>=sample.width||v>=sample.height)return false;
                // Count painted snow and foundation, not only the opaque core.
                return px[(v*sample.width+u)*4+3]>40;
              };
              const edge=[];
              for(let y=Math.floor(top);y<top+rect.height*scale;y+=2)
                for(let x=Math.floor(left);x<left+rect.width*scale;x+=2)
                  if(opaque(x,y) && (!opaque(x+3,y)||!opaque(x-3,y)||!opaque(x,y+3)||!opaque(x,y-3)))
                    edge.push([x,y]);
              // Follow the same Catmull-Rom samples the renderer strokes.
              const samples=[];
              const ratio=layout.compression;
              for(let i=0;i<line.length-1;i++){
                const [a,b,c,d]=[line[i-1]??line[i],line[i],line[i+1],line[i+2]??line[i+1]];
                const count=Math.max(1,Math.ceil(Math.hypot(c[0]-b[0],(c[1]-b[1])/ratio)/2));
                for(let j=0;j<count;j++){
                  const t=j/count;
                  samples.push(b.map((v,k)=>v+.5*t*(c[k]-a[k]+t*(2*a[k]-5*v+4*c[k]-d[k]+
                    t*(3*(v-c[k])+d[k]-a[k])))));
                }
              }
              samples.push(line.at(-1));
              let best=1e9, strong=0;
              for(const [x,y] of samples){
                if(opaque(x,y))continue;
                let hit=false;
                for(let dy=-8;dy<=8;dy++)for(let dx=-8;dx<=8;dx++){
                  const rx=Math.round(x+dx), ry=Math.round(y+dy);
                  if(road(rx,ry)<70 || opaque(rx,ry))continue;
                  hit=true;
                  for(const [ax,ay] of edge){
                    const d=Math.hypot(rx-ax,(ry-ay)/layout.compression);
                    if(d<best)best=d;
                  }
                }
                if(hit)strong++;
              }
              if(!(best<=6))issues.push('plot '+(plot.number+1)+' road gap '+best.toFixed(1));
              if(strong<8)issues.push('plot '+(plot.number+1)+' has no visible approach');
            }
            return issues;
          },{layout,paths});
          assert.deepEqual(gaps,[]);
        };
        const checkSelection=async ()=>{
          await loc('[data-plot="5"] .trial-pin').click();
          const report=await p.evaluate(()=>{
            const lot=document.querySelector('[data-plot="5"]');
            const before=getComputedStyle(lot,'::before');
            const rim=document.querySelector('.trial-selection-rim');
            const corners=document.querySelector('.trial-selection-corners');
            if(!rim||!corners)return {missing:true};
            const box=rim.getBBox();
            const dash=corners.getAttribute('stroke-dasharray')||'';
            const period=dash.split(/[ ,]+/).map(Number).reduce((a,b)=>a+b,0);
            const length=Number(corners.getAttribute('pathLength'));
            const nums=(rim.getAttribute('d')||'').match(/-?\d+(?:\.\d+)?/g)?.map(Number)||[];
            const foundation=nums.length>=6?Math.abs(nums[2]*2)/Math.abs(nums[1]*2):0;
            return {
              frame:before.content!=='none' && before.borderTopWidth!=='0px',
              width:box.width, height:box.height, foundation,
              period, length, divides:length>0 && Math.abs(length/period-Math.round(length/period))<1e-6
            };
          });
          assert.equal(report.missing,undefined);
          assert.equal(report.frame,false);
          assert.equal(report.divides,true);
          assert.equal(report.period,25);
          assert.equal(report.length,100);
          assert(report.width>report.height*1.4, 'selection is not isometric');
          assert(Math.abs(report.width/report.height-report.foundation)<0.2, 'selection does not follow the foundation');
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
              await checkApproaches();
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
          await checkSelection();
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
