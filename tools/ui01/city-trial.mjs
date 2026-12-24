// Uses the disposable UI-02 stack only. No account credentials are persisted.
import {chromium,firefox} from 'playwright';
import {createRequire} from 'node:module';
import {randomBytes} from 'node:crypto';
import {existsSync,mkdirSync,readFileSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import assert from 'node:assert/strict';

const cityTrialBuild=process.env.IRONWINTER_CITY_TRIAL_BUILD==='1';
const previewRoot=cityTrialBuild?'output':'apps/web';
const previewOut=cityTrialBuild?'ui-03a-dist':'dist';
if(!cityTrialBuild && !existsSync('apps/web/dist/index.html')){
  const r=spawnSync('pnpm',['--dir','apps/web','build'],{stdio:'inherit'});
  if(r.status!==0)process.exit(r.status??1);
}
async function ensureModernCityView(page, email){
  if(!email)return;
  await page.evaluate(em=>{try{localStorage.setItem('ironwinter-city-view:'+em,'modern')}catch{/* blocked */}},email);
  if(await page.locator('.plot-grid').count()){
    const modern=page.getByRole('button',{name:/New city view|Nowy widok/i});
    if(await modern.count())await modern.click();
  }
}
async function openPlayableCity(page, loc, email){
  if(!cityTrialBuild)await ensureModernCityView(page,email);
  if(cityTrialBuild){
    if(!await loc('.trial-playable').count()){
      const entry=page.getByRole('button',{name:/UI-03A/});
      if(await entry.count())await entry.click();
    }
    await loc('.trial-playable').first().waitFor({timeout:60000});
  }else await loc('.trial-playable').first().waitFor({timeout:60000});
  await page.evaluate(()=>{const d=document.querySelector('.trial-diagnostics');if(d)d.open=false;});
}
async function switchToClassicCity(page, loc){
  if(cityTrialBuild)await loc('.trial-bar button').last().click();
  else await page.getByRole('button',{name:/Classic city view|Widok klasyczny/i}).click();
  await loc('.plot-grid').waitFor();
}

const layout=JSON.parse(readFileSync('apps/web/src/city-trial/anchors.json'));
const paths=JSON.parse(readFileSync('apps/web/src/city-trial/paths.json'));
const dir='output/playwright/ui-03g/';
mkdirSync(dir,{recursive:true});
const diag=q=>q.locator('.trial-diagnostics');
const openDiag=async q=>{await diag(q).evaluate(el=>{el.open=true});};
const studyRadio=q=>diag(q).locator('[role=radiogroup] button[role=radio]').first();
const liveRadio=q=>diag(q).locator('[role=radiogroup] button[role=radio]').nth(1);
const enterStudy=async q=>{
  await openDiag(q);
  if(await studyRadio(q).getAttribute('aria-checked')!=='true')await studyRadio(q).click();
};
const enterLive=async q=>{
  await openDiag(q);
  if(await liveRadio(q).getAttribute('aria-checked')!=='true')await liveRadio(q).click();
};
const server=await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile:false,root:previewRoot,build:{outDir:previewOut},
  preview:{host:'127.0.0.1',port:4188,strictPort:true,
    proxy:{'/api':{target:'http://127.0.0.1:8193',ws:true}},
    headers:{'Content-Security-Policy':"default-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self' ws://127.0.0.1:4188"}
  }
});
function trackArt(page, bucket){
  page.on('response',async res=>{
    const url=res.url();
    if(!/\.(webp|svg)(\?|$)/.test(url))return;
    let bytes=0;
    try{bytes=(await res.body()).length}catch{/* detached */}
    bucket.push({url:new URL(url).pathname,status:res.status(),bytes:res.status()===304?0:bytes});
  });
}
const player='survey'+Date.now()+'@ui03.example.com', password=randomBytes(20).toString('hex');
const twelveIds=['generator','command_center','housing','barracks','coal_mine','iron_mine','warehouse','greenhouse','guard_tower','oil_derrick','fortification','heating_station'];
function twelveSurvivalCity(city){
  return {...city, clock:{...city.clock,paused:true},
    plots:layout.plots.map((anchor,i)=>({
      number:anchor.number, ring:anchor.ring, building:twelveIds[i], level:1, unlocked:true,
      quotes:[], condition:1000, temperature_centi:-1400, workers:3, repair_quote:null,
    })), jobs:[]};
}
function trialJob(overrides){
  return {id:'22222222-2222-4222-8222-222222222222', plot:0, building:'generator', target_level:1,
    kind:'construction', status:'active', started_us:0, due_us:36000000000,
    paused_reason:null, remaining_work_us:null, cost:{steel:100000, components:5000}, ...overrides};
}
function mixedTwelveCity(city){
  const base=twelveSurvivalCity(city);
  const gameUs=base.clock.game_us;
  base.plots=base.plots.map(p=>{
    if(p.number===1) return {...p, building:'command_center', level:1, condition:600,
      repair_quote:{cost:{steel:10000, components:500}, duration_us:30000000}};
    if(p.number===3) return {...p, building:'barracks', level:1};
    if(p.number===5) return {...p, building:'coal_mine', level:0};
    return p;
  });
  base.jobs=[
    trialJob({plot:3, building:'barracks', target_level:2, paused_reason:'workforce',
      remaining_work_us:12000000000, started_us:gameUs, due_us:gameUs+72000000000}),
    trialJob({plot:5, building:'coal_mine', target_level:1, started_us:gameUs, due_us:gameUs+36000000000}),
  ];
  return base;
}
async function assertTrialPlotFormGaps(page){
  const maxGap=await page.evaluate(()=>{
    let max=0;
    for(const form of document.querySelectorAll('.trial-plot-panel form')){
      const kids=[...form.children].filter(el=>getComputedStyle(el).display!=='none');
      for(let i=1;i<kids.length;i++){
        const gap=kids[i].getBoundingClientRect().top-kids[i-1].getBoundingClientRect().bottom;
        if(gap>max)max=gap;
      }
    }
    return max;
  });
  assert(maxGap<=12.5,`plot panel form gap ${maxGap}px exceeds 12px`);
}
const boardTops=[];
const boardWidths=[];
const liveColdPlates=[];
function boardLimit(width){
  return width<=390?500:width<=768?528:width<=1280?540:560;
}
async function assertTrialShellFacts(page, lang){
  assert(await page.locator('.world-line').isVisible(),'world-line must stay visible in trial on small screens');
  assert(await page.locator('.trial-compact-metrics').isVisible(),'trial compact metrics must stay visible');
  const worldLine=await page.locator('.world-line').innerText();
  assert(/°C/.test(worldLine),`weather line missing in world-line: ${worldLine}`);
  const metrics=await page.locator('.trial-compact-metrics').innerText();
  const pop=lang==='pl'?/Ludność|Populacja/i:/Population/i;
  const store=lang==='pl'?/Magazyn|pojemno/i:/Storage|capacity/i;
  assert(pop.test(metrics),`population missing in compact metrics: ${metrics}`);
  assert(store.test(metrics),`storage missing in compact metrics: ${metrics}`);
}
async function assertBoardAndBadges(page, width){
  await page.evaluate(()=>window.scrollTo(0,0));
  assert(await page.locator('.hud').isVisible(),'resource hud must stay visible in trial');
  const rail=page.locator('#rail-trigger');
  if(width<=1000){
    assert(await rail.isVisible(),'navigation rail trigger must stay present in trial');
    const expanded=await rail.getAttribute('aria-expanded');
    if(expanded!=='true')await rail.click();
    assert(await page.locator('#destinations').isVisible(),'navigation destinations must be reachable in trial');
    if(await rail.getAttribute('aria-expanded')==='true')await rail.click();
    assert(await rail.getAttribute('aria-expanded')!=='true','navigation rail must collapse before board geometry checks');
  }else assert(await page.locator('#destinations').isVisible(),'navigation destinations must be reachable in trial');
  const boardGeom=await page.locator('.trial-board').evaluate(()=>{
    const n=document.querySelector('.trial-board');
    const r=n.getBoundingClientRect();
    const visible=Math.min(r.bottom,innerHeight)-Math.max(r.top,0);
    const view=document.querySelector('.trial-viewport');
    return {top:r.top, visible, width:r.width, vh:innerHeight,
      viewScroll:view?view.scrollWidth-view.clientWidth:0};
  });
  boardTops.push({width, boardTop:Math.round(boardGeom.top), boardVisible:Math.round(boardGeom.visible)});
  boardWidths.push({width, boardWidth:Math.round(boardGeom.width), viewOverflow:Math.round(boardGeom.viewScroll||0)});
  const boardW=Math.round(boardGeom.width);
  if(width<=767){
    assert(boardW>=799,`board width ${boardW}px should stay 800px scrollable at width ${width}`);
  }else if(width>=768 && width<=1239){
    assert((boardGeom.viewScroll||0)<=1,`trial-viewport horizontal scroll ${boardGeom.viewScroll}px at width ${width}`);
    assert(boardW>=700,`stacked board width ${boardW}px below 700px at width ${width}`);
    const docScroll=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
    assert(docScroll<=1,`document horizontal scroll ${docScroll}px at width ${width}`);
  }else if(width>=1240){
    assert((boardGeom.viewScroll||0)<=1,`trial-viewport horizontal scroll ${boardGeom.viewScroll}px at width ${width}`);
    assert(boardW>=700,`side-by-side board width ${boardW}px below 700px at width ${width}`);
  }
  const limit=boardLimit(width);
  assert(boardGeom.top<=limit,`board top ${boardGeom.top}px exceeds ${limit}px at width ${width} (shell present)`);
  assert(boardGeom.visible>=72,`only ${boardGeom.visible}px of board visible in viewport at width ${width}`);
  const clipSel=width<=767?'.trial-board':'.trial-viewport';
  const overlaps=await page.evaluate(sel=>{
    const hit=(a,b)=>a.left<b.right-1 && a.right>b.left+1 && a.top<b.bottom-1 && a.bottom>b.top+1;
    const board=document.querySelector(sel)?.getBoundingClientRect();
    const clip=(r,plot,label)=>board && (r.left<board.left+1||r.right>board.right-1||r.top<board.top+1||r.bottom>board.bottom-1)
      ?`${label} clipped plot ${plot}`:'';
    const unionRect=rects=>{
      if(!rects.length) return null;
      let l=Infinity,t=Infinity,r=-Infinity,b=-Infinity;
      for(const x of rects){
        l=Math.min(l,x.left); t=Math.min(t,x.top);
        r=Math.max(r,x.right); b=Math.max(b,x.bottom);
      }
      return {left:l,top:t,right:r,bottom:b,width:r-l,height:b-t};
    };
    const markBounds=mark=>{
      if(mark.classList.contains('trial-badge')){
        const box=mark.getBoundingClientRect();
        const range=document.createRange();
        range.selectNodeContents(mark);
        const text=[...range.getClientRects()].filter(r=>r.width>=1||r.height>=1);
        const u=unionRect([box,...text]);
        return u?[u]:[box];
      }
      return [mark.getBoundingClientRect()];
    };
    const issues=[];
    for(const badge of document.querySelectorAll('.trial-badge')){
      const plot=badge.closest('[data-plot]')?.dataset.plot;
      if(badge.scrollWidth>badge.clientWidth+1)
        issues.push(`plot ${plot} badge text wider than box (${badge.className})`);
      if(badge.scrollHeight>badge.clientHeight+1)
        issues.push(`plot ${plot} badge text taller than box (${badge.className})`);
      const box=badge.getBoundingClientRect();
      const range=document.createRange();
      range.selectNodeContents(badge);
      for(const rect of range.getClientRects()){
        if(rect.width<1 && rect.height<1) continue;
        if(rect.left<box.left-1||rect.right>box.right+1||rect.top<box.top-1||rect.bottom>box.bottom+1)
          issues.push(`plot ${plot} badge text outside box (${badge.className})`);
      }
    }
    for(const lot of document.querySelectorAll('[data-plot]')){
      const marks=[...lot.querySelectorAll('.trial-badge,.trial-pin,progress.trial-lot-progress')];
      const boxes=marks.flatMap(mark=>markBounds(mark).map(r=>({mark,r})));
      for(const {mark,r} of boxes){
        const c=clip(r,lot.dataset.plot,mark.className);
        if(c) issues.push(c);
      }
      for(let i=0;i<boxes.length;i++){
        for(let j=i+1;j<boxes.length;j++){
          if(boxes[i].mark===boxes[j].mark) continue;
          if(hit(boxes[i].r,boxes[j].r))
            issues.push(`plot ${lot.dataset.plot} intra: ${boxes[i].mark.className} vs ${boxes[j].mark.className}`);
        }
      }
      for(const {mark,r} of boxes){
        if(!mark.classList.contains('trial-badge')) continue;
        for(const other of document.querySelectorAll('[data-plot]')){
          if(other===lot) continue;
          for(const target of other.querySelectorAll('.trial-pin,.trial-badge,progress.trial-lot-progress,.trial-empty')){
            for(const tr of markBounds(target)){
              if(hit(r,tr))
                issues.push(`plot ${lot.dataset.plot} badge overlaps plot ${other.dataset.plot}`);
            }
          }
        }
      }
    }
    return [...new Set(issues)];
  },clipSel);
  assert.deepEqual(overlaps,[]);
  const tempSize=await page.locator('.trial-badge-temp').first().evaluate(el=>parseFloat(getComputedStyle(el).fontSize));
  if(width>=768 && width<=1319)assert(tempSize>=8.5,`temperature badge ${tempSize}px font below .56rem at width ${width}`);
}
try{
  const overlapWidths=new Set([1672,1280,768,390]);
  for(const [engine,width,height,dpr,lang] of [
    [chromium,1672,941,1,'pl'],[chromium,1672,941,1,'en'],
    [firefox,1920,1080,2,'en'],
    [chromium,1280,800,1,'pl'],[chromium,1280,800,1,'en'],
    [chromium,768,1024,1,'pl'],[chromium,768,1024,1,'en'],
    [firefox,390,844,2,'pl'],[chromium,390,844,2,'en'],
  ]){
    const b=await engine.launch(engine===chromium?{channel:'msedge',args:['--no-proxy-server']}:{});
    const page=await b.newPage({viewport:{width,height},deviceScaleFactor:dpr});
    const requests=[];
    trackArt(page,requests);
    const loc=q=>page.locator(q);
    const id=engine.name()+'-'+width+'-'+lang;
    const posts=[],commands=[],errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{
      if(r.method()!=='POST')return;
      const path=new URL(r.url()).pathname;
      posts.push(path);
      let body=null;
      try{body=JSON.parse(r.postData()||'null')}catch{/* ignore */}
      commands.push({path,body});
    });
    page.setDefaultTimeout(7500);
    const shot=async label=>{
      await page.locator('.trial img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
      await page.screenshot({path:dir+id+'-'+label+'.png',fullPage:true});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    };
    const first=width===1672 && lang==='pl';
    try{
      await page.goto('http://127.0.0.1:4188/');
      await loc('.language select').selectOption(lang);
      await loc('[name=email]').fill(player);
      await loc('[name=password]').fill(password);
      if(first){
        const wait=page.waitForResponse(r=>r.url().endsWith('/auth/register'));
        await loc('[value=register]').click();
        assert.equal((await wait).status(),202);
      }
      await loc('[value=login]').click();
      const worlds=first?['Nordhafen','Winterhold','Polaris']:['Nordhafen'];
      for(let wi=0;wi<worlds.length;wi++){
        const world=worlds[wi];
        if(wi>0)await page.getByRole('button',{name:/worlds|serwery/i}).click();
        const response=page.waitForResponse(async r=>r.url().endsWith('/city') && r.status()===200 &&
          (await r.json()).world.name===world,{timeout:30000});
        await loc('.world-card').filter({hasText:world}).locator('button').click();
        if(first){
          await loc('.join-panel input').fill(world+' Station');
          await loc('.join-panel [type=submit]').click();
        }
        await loc('.world-line').filter({hasText:world}).waitFor();
        const city=await (await response).json();
        assert.equal(city.world.name,world);
        const before=posts.length;
        let artBaseline=0;
        for(const visit of world==='Nordhafen'?['cold','warm']:['switch']){
          if(visit==='warm')await page.reload();
          requests.length=0;
          await openPlayableCity(page,loc,player);
          await loc('.trial-terrain').waitFor();
          const sum=key=>requests.filter(r=>r.url.includes(key)).reduce((n,r)=>n+r.bytes,0);
          const webpBytes=()=>requests.filter(r=>/\.webp(\?|$)/i.test(r.url)).reduce((n,r)=>n+r.bytes,0);
          const legacyTerrain=()=>cityTrialBuild
            ? requests.filter(r=>r.url.includes('/terrain--') && !r.url.includes('terrain-v2')).reduce((n,r)=>n+r.bytes,0)
            : requests.filter(r=>/terrain--/i.test(r.url) && !/terrain-v2/i.test(r.url)).reduce((n,r)=>n+r.bytes,0);
          if(world==='Nordhafen' && visit==='cold'){
            await loc('.trial img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
            const perfWebp=await page.evaluate(()=>performance.getEntriesByType('resource')
              .filter(e=>/\.webp/i.test(e.name))
              .reduce((n,e)=>n+(e.transferSize||e.encodedBodySize||0),0));
            const liveArt=cityTrialBuild ? sum('terrain-v2--')+sum('--city--') : Math.max(webpBytes(),perfWebp);
            assert(liveArt>0 && legacyTerrain()===0,`live cold art missing at dpr ${dpr}`);
            assert(liveArt<=2048*1024,`live cold plate ${liveArt} B exceeds 2 MiB at dpr ${dpr} (${id})`);
            const terrainPart=cityTrialBuild ? sum('terrain-v2--') : sum('terrain-v2');
            const spritePart=cityTrialBuild ? sum('--city--') : Math.max(0,liveArt-terrainPart);
            liveColdPlates.push({id, dpr, liveArt, terrain:terrainPart, sprites:spritePart});
            console.log(id,visit,'liveCold',liveArt,'terrain',terrainPart,'sprites',spritePart,'dpr',dpr);
            await assertBoardAndBadges(page,width);
            if(width===390 || width===768){
              await assertTrialShellFacts(page,lang);
              await page.route('**/api/v1/**/city',r=>r.abort(),{times:1});
              await loc('.world-line [role=alert]').waitFor();
              await loc('.world-line [role=alert]').waitFor({state:'detached', timeout:15000});
              await page.unroute('**/api/v1/**/city');
            }
            assert(await loc('.trial-terrain').evaluate((n,d,ct)=>{
              if(ct) return n.currentSrc.includes('terrain-v2--'+d+'x');
              return n.complete && n.naturalWidth>0 && /terrain-v2/i.test(n.currentSrc);
            },dpr,cityTrialBuild));
            const occupied=twelveSurvivalCity(city);
            requests.length=0;
            await page.route('**/api/v1/**/city',route=>route.fulfill({json:occupied}));
            await page.reload();
            await openPlayableCity(page,loc,player);
            await loc('.trial-terrain').waitFor();
            await loc('.trial-lot img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
            const plateBytes=requests.filter(r=>/\.webp/.test(r.url)).reduce((n,r)=>n+r.bytes,0);
            assert(plateBytes<=2048*1024,`twelve-building cold plate ${plateBytes} B exceeds 2 MiB at dpr ${dpr}`);
            console.log(id,visit,'twelveCold',plateBytes,'dpr',dpr);
            assert.equal(await loc('.trial-lot img').count(),12,'twelve occupied sprites required for label overlap check');
            if(overlapWidths.has(width)){
              await page.route('**/api/v1/**/city',route=>route.fulfill({json:mixedTwelveCity(city)}));
              await page.reload();
              await openPlayableCity(page,loc,player);
              await loc('.trial-lot img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
              await assertBoardAndBadges(page,width);
              const damageText=await loc('[data-plot="1"] .trial-badge-damage').innerText();
              if(lang==='pl')assert(/Wymaga naprawy/i.test(damageText),`damage badge: ${damageText}`);
              else assert(/needs repair/i.test(damageText),`damage badge: ${damageText}`);
            }
            if(first && width===1672 && visit==='cold'){
              for(const probe of [1000,1001,1070,1239,1240,1319,1320]){
                await page.setViewportSize({width:probe,height:941});
                await page.evaluate(()=>window.scrollTo(0,0));
                const rail=page.locator('#rail-trigger');
                if(probe<=1000){
                  if(await rail.getAttribute('aria-expanded')!=='true')await rail.click();
                  if(await rail.getAttribute('aria-expanded')==='true')await rail.click();
                }
                const geom=await page.locator('.trial-board').evaluate(()=>{
                  const n=document.querySelector('.trial-board');
                  const r=n.getBoundingClientRect();
                  const view=document.querySelector('.trial-viewport');
                  return {boardWidth:r.width, viewScroll:view?view.scrollWidth-view.clientWidth:0};
                });
                boardWidths.push({width:probe, boardWidth:Math.round(geom.boardWidth), viewOverflow:Math.round(geom.viewScroll||0)});
                const docScroll=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
                assert(docScroll<=1,`document horizontal scroll at probe ${probe}`);
                if(probe<=1239){
                  assert((geom.viewScroll||0)<=1,`viewport overflow at probe ${probe}`);
                  assert(geom.boardWidth>=700,`board ${geom.boardWidth}px at probe ${probe}`);
                }else assert((geom.viewScroll||0)<=1,`viewport overflow at probe ${probe}`);
              }
              await page.setViewportSize({width:1672,height:941});
              await page.evaluate(()=>window.scrollTo(0,0));
            }
            await page.unroute('**/api/v1/**/city');
            artBaseline=requests.length;
          }else{
            await loc('.trial img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
            assert(await loc('.trial-terrain').evaluate((n,d,ct)=>{
              if(ct) return n.currentSrc.includes('terrain-v2--'+d+'x');
              return n.complete && n.naturalWidth>0 && /terrain-v2/i.test(n.currentSrc);
            },dpr,cityTrialBuild));
            console.log(id,visit,'plate',sum('terrain-v2--'),'sprites',sum('--city--'),'art',sum(''),'304',requests.filter(r=>r.status===304).length);
          }
          if(visit==='warm'){
            const warm=requests.slice(artBaseline);
            assert.equal(warm.reduce((n,r)=>n+r.bytes,0),0);
            artBaseline=requests.length;
          }
        }
        const lots=loc('.trial-lot');
        assert.equal(await lots.count(),12);
        if(first && world!=='Polaris'){
          assert(await loc('.trial-plot-panel').isVisible());
          assert(await loc('.queue').isVisible());
        }
        if(world==='Nordhafen' && width===1280 && lang==='pl'){
          const empty1280=city.plots.find(p=>p.unlocked && !p.building);
          if(empty1280){
            await loc('[data-plot="'+empty1280.number+'"]').click();
            await assertTrialPlotFormGaps(page);
          }
        }
        if(first && world==='Nordhafen'){
          await page.getByRole('button',{name:/Production|Produkcja/i}).click();
          await loc('#survival-heading').waitFor();
          await page.getByRole('button',{name:/Quests|Zadania/i}).click();
          await loc('#quest-heading').waitFor();
          const pausedClock={...city,clock:{...city.clock,paused:true}};
          const repairCity={...pausedClock,plots:pausedClock.plots.map(p=>p.number===1?{...p,condition:600,
            repair_quote:{cost:{steel:10000,components:500},duration_us:30000000}}:p)};
          await page.route('**/api/v1/**/city',route=>route.fulfill({json:repairCity}));
          await page.reload();
          await openPlayableCity(page,loc,player);
          await loc('[data-plot="1"]').focus();
          await page.keyboard.press('Enter');
          await loc('.repair-form').waitFor();
          await assertTrialPlotFormGaps(page);
          const upgradeCity={...pausedClock,jobs:[],
            plots:pausedClock.plots.map(p=>p.number===1?{...p,building:'command_center',level:1,
              quotes:[{building:'command_center',target_level:2,cost:{steel:50000,components:2000},
                duration_us:60000000000,research_unlocked:true}]}:p)};
          await page.route('**/api/v1/**/city',route=>route.fulfill({json:upgradeCity}));
          await page.reload();
          await openPlayableCity(page,loc,player);
          await loc('[data-plot="1"]').focus();
          await page.keyboard.press('Enter');
          await loc('.trial-plot-panel form button').filter({hasText:/rozbudow|upgrade/i}).waitFor();
          await assertTrialPlotFormGaps(page);
          await page.unroute('**/api/v1/**/city');
          await page.reload();
          await openPlayableCity(page,loc,player);
          const empty=city.plots.find(p=>p.unlocked && !p.building);
          assert.ok(empty,'Nordhafen must have an empty unlocked plot');
          await loc('[data-plot="'+empty.number+'"]').click();
          await assertTrialPlotFormGaps(page);
          const construct=loc('.trial-plot-panel button').filter({hasText:/Start construction|Rozpocznij budowę/});
          assert.ok(await construct.isEnabled(),'construction control must be enabled');
          const built=commands.filter(c=>c.path.endsWith('/city/construction')).length;
          const wait=page.waitForResponse(r=>r.request().method()==='POST' && r.url().includes('/city/construction'));
          await construct.click();
          await wait;
          assert.equal(commands.filter(c=>c.path.endsWith('/city/construction')).length,built+1);
          assert.equal(commands.at(-1).body?.plot,empty.number);
        }
        if(first && world==='Polaris'){
          assert.equal(city.survival!=null,true);
          await loc('.trial-panel-tabs button').first().click();
          await loc('.survival .secondary').click();
          await loc('.survival-editor').waitFor();
          const heatBefore=commands.length;
          await loc('.survival-editor button').filter({hasText:/save|zapisz/i}).click();
          await page.waitForResponse(r=>r.request().method()==='POST' && r.url().includes('/city/survival'));
          assert.equal(commands.length,heatBefore+1);
        }
        if(cityTrialBuild){
        const studyCmdStart=commands.length;
        await enterStudy(page);
        assert.equal(await loc('.trial-lot img').count(),12);
        if(first && world==='Nordhafen' && width>=1672){
          await diag(page).locator('[name=study]').selectOption('full');
          requests.length=0;
          await loc('.trial-lot img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
          const sum=key=>requests.filter(r=>r.url.includes(key)).reduce((n,r)=>n+r.bytes,0);
          console.log(id,'full12','art',sum(''),'sprites',sum('--city--'),'dpr',dpr);
          assert.equal(await loc('.trial-lot img').count(),12,'all twelve study sprites visible');
          if(sum('')>0)assert(sum('')<=2*1024*1024);
        }
        await shot(world+'-study');
        const view=diag(page).locator('select').nth(1);
        const plate=diag(page).locator('[name=plate]');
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
        await diag(page).locator('[name=rings]').check();
        await shot(world+'-registration-rings');
        await diag(page).locator('[name=rings]').uncheck();
        await view.selectOption('buildings');
        assert.equal(await loc('.trial-lot img').count(),12);
        const checkGround=async ()=>{
          await loc('.trial-board canvas').evaluateAll(nodes=>Promise.all(nodes.map(()=>new Promise(resolve=>requestAnimationFrame(()=>resolve(true))))));
          await page.waitForFunction(()=>[...document.querySelectorAll('.trial-board canvas')].every(c=>c.dataset.ready==='1'));
          const issues=await page.evaluate(layout=>{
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
          await diag(page).locator('[name=baseline]').click();
          assert.equal(await loc('.trial-board canvas').count(),0);
          await shot(world+'-'+label+'-before');
          for(const [name,layer] of [['contact','shadows'],['network','roads'],['blend','snow']]){
            await diag(page).locator('[name='+name+']').check();
            assert.equal(await loc('.trial-board canvas').count(),1);
            await shot(world+'-'+label+'-'+layer);
            await diag(page).locator('[name='+name+']').uncheck();
          }
          await diag(page).locator('[name=combined]').click();
          assert.deepEqual(await loc('.trial-board canvas').evaluateAll(nodes=>nodes.map(c=>c.dataset.layer)),['network','blend','contact']);
          await shot(world+'-'+label+'-after');
          await checkGround();
        };
        const checkApproaches=async ()=>{
          await page.locator('.trial-lot img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
          await page.waitForFunction(()=>{
            const canvas=document.querySelector('canvas[data-layer=network]');
            return !!canvas && (canvas.dataset.ready===undefined || canvas.dataset.ready==='1');
          });
          const gaps=await page.evaluate(async ({layout,paths})=>{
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
          const report=await page.evaluate(()=>{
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
          await diag(page).locator('[name=combined]').click();
          for(const id of ['full','batch1','batch2']){
            await loc('[name=study]').selectOption(id);
            for(const on of [false,true]){
              await diag(page).locator('[name=rings]').setChecked(on);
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
        await diag(page).locator('[name=rings]').check();
        assert.equal(await loc('.trial-rings ellipse').count(),3);
        await shot(world+'-rings');
        await diag(page).locator('[name=roads]').check();
        assert.equal(await loc('.trial-roads line').count(),8);
        await diag(page).locator('[name=rings]').uncheck();
        assert.equal(await loc('.trial-rings').count(),0);
        await shot(world+'-roads');
        await diag(page).locator('[name=fallback]').check();
        assert.equal(await loc('.trial-terrain').count(),0);
        await diag(page).locator('[name=fallback]').uncheck();
        await diag(page).locator('[name=roads]').uncheck();
        await diag(page).locator('[name=rings]').uncheck();
        await view.selectOption('interactive');
        }
        if(!cityTrialBuild && first && world==='Nordhafen'){
          await page.route('**/api/v1/**/city',route=>route.fulfill({json:twelveSurvivalCity(city)}));
          await page.reload();
          await openPlayableCity(page,loc,player);
          await loc('.trial-lot img').first().waitFor();
        }
        const checkGround=async ()=>{
          await loc('.trial-board canvas').evaluateAll(nodes=>Promise.all(nodes.map(()=>new Promise(resolve=>requestAnimationFrame(()=>resolve(true))))));
          await page.waitForFunction(()=>[...document.querySelectorAll('.trial-board canvas')].every(c=>c.dataset.ready==='1'));
          const issues=await page.evaluate(layout=>{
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
        const checkApproaches=async ()=>{
          await page.locator('.trial-lot img').evaluateAll(nodes=>Promise.all(nodes.map(img=>img.decode())));
          await page.waitForFunction(()=>{
            const canvas=document.querySelector('canvas[data-layer=network]');
            return !!canvas && (canvas.dataset.ready===undefined || canvas.dataset.ready==='1');
          });
          const gaps=await page.evaluate(async ({layout,paths})=>{
            const canvas=document.querySelector('canvas[data-layer=network]');
            const blend=document.querySelector('canvas[data-layer=blend]');
            const {data}=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height);
            const snow=blend.getContext('2d').getImageData(0,0,blend.width,blend.height).data;
            const road=(x,y)=>{
              x=Math.round(x); y=Math.round(y);
              if(x<1||y<1||x>=canvas.width-1||y>=canvas.height-1)return 0;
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
                return px[(v*sample.width+u)*4+3]>40;
              };
              const edge=[];
              for(let y=Math.floor(top);y<top+rect.height*scale;y+=2)
                for(let x=Math.floor(left);x<left+rect.width*scale;x+=2)
                  if(opaque(x,y) && (!opaque(x+3,y)||!opaque(x-3,y)||!opaque(x,y+3)||!opaque(x,y-3)))
                    edge.push([x,y]);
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
          const report=await page.evaluate(()=>{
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
        if(width===390){
          await loc('.trial-jump').selectOption('10');
          assert(await loc('.trial-viewport').evaluate(n=>n.scrollLeft>300));
          await loc('.trial-jump').selectOption('9');
          assert.equal(await loc('.trial-viewport').evaluate(n=>n.scrollLeft),0);
        }
        const bad=await page.evaluate(layout=>{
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
        if(width>=1672 && first && world==='Nordhafen'){
          // The generator and HQ image rectangles intersect. The front layer wins,
          // while the rear lot's numbered control stays selectable above both.
          const hit=await page.evaluate(()=>{
            const rect=n=>document.querySelector('[data-plot="'+n+'"] img').getBoundingClientRect();
            const a=rect(0),b=rect(1);
            const x=(Math.max(a.left,b.left)+Math.min(a.right,b.right))/2;
            const y=(Math.max(a.top,b.top)+Math.min(a.bottom,b.bottom))/2;
            return document.elementsFromPoint(x,y).filter(e=>e.matches('.trial-lot img')).map(e=>e.dataset.building);
          });
          assert.deepEqual(hit,['generator','command_center']);
        }
        if(first && world==='Nordhafen'){
        for(const a of layout.plots){
          const button=loc('[data-plot="'+a.number+'"]');
          if(width===390)await loc('.trial-jump').selectOption(String(a.number));
          await button.locator('.trial-pin').click();
          assert.equal(await button.getAttribute('aria-pressed'),'true');
          assert.ok(await loc('.trial-plot-panel #plot-heading, .trial-plot-panel h2').count());
          if(cityTrialBuild && a.number>=9){
            const name=await button.locator('img').getAttribute('data-building');
            await loc('aside [data-building="'+name+'"]').waitFor();
            await shot(world+'-'+name);
          }
        }
        }
        if(!cityTrialBuild && first && world==='Nordhafen'){
          await checkGround();
          await checkApproaches();
          await checkSelection();
        }
        if(cityTrialBuild){
        const study=diag(page).locator('[name=study]');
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
          await diag(page).locator('[name=combined]').click();
          await diag(page).locator('[name=rings]').uncheck();
          await checkSelection();
          await loc('[data-plot="5"] .trial-pin').click();
          assert(await loc('[data-plot="5"]').evaluate(l=>{
            const img=l.querySelector('img');
            return l.getAttribute('aria-pressed')==='true'
              && img && getComputedStyle(img).filter.includes('brightness');
          }));
          await diag(page).locator('[name=rings]').check();
          assert.equal(await loc('.trial-rings ellipse').count(),3);
          assert(await loc('[data-plot="5"]').evaluate(l=>l.getAttribute('aria-pressed')==='true'));
          await diag(page).locator('[name=rings]').uncheck();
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
        assert.deepEqual(commands.slice(studyCmdStart).map(c=>c.path),[],'study browsing must not POST');
        await enterLive(page);
        }
        if(!cityTrialBuild){
          await page.unroute('**/api/v1/**/city').catch(()=>{});
          await page.reload();
          await openPlayableCity(page,loc,player);
        }
        const liveRes=await page.request.get('http://127.0.0.1:4188/api/v1/worlds/'+city.world.id+'/city');
        assert.equal(liveRes.status(),200);
        const liveCity=await liveRes.json();
        for(const plot of liveCity.plots){
          const button=loc('[data-plot="'+plot.number+'"]');
          assert.equal(await button.getAttribute('data-locked'),String(!plot.unlocked));
          const job=liveCity.jobs.find(j=>j.plot===plot.number && j.status==='active');
          const expectsImg=Boolean(plot.building && ((plot.level??0)>0 || job));
          const imgs=await button.locator('img').count();
          assert.equal(imgs,expectsImg?1:0);
        }
        await lots.last().focus();
        await page.keyboard.press('Enter');
        assert.equal(await lots.last().getAttribute('aria-pressed'),'true');
        await shot(world+'-live');
        await switchToClassicCity(page,loc);
        assert.equal(await loc('.plot-grid button').count(),12);
        for(const anchor of layout.plots){
          assert.equal(await loc('.plot-grid button').nth(anchor.number).innerText().then(s=>parseInt(s)),anchor.number+1);
        }
        console.log(id,world,'passed');
        if(first && world==='Nordhafen')await loc('#destinations button').first().click();
      }
      await loc('.identity button').click();
      await loc('[name=email]').waitFor();
      assert.deepEqual(errors,[]);
    }catch(error){await page.screenshot({path:dir+'failure.png'}); throw error}
    finally{await b.close()}
  }
  console.log('boardTops', JSON.stringify(boardTops));
  console.log('boardWidths', JSON.stringify(boardWidths));
  console.log('liveColdPlates', JSON.stringify(liveColdPlates));
}finally{server.httpServer.close()}
