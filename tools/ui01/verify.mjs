import { chromium, firefox } from 'playwright';
import axe from 'axe-core';
import sharp from 'sharp';
import assert from 'node:assert/strict';
import { readFileSync, mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';

const assets = JSON.parse(readFileSync('assets/manifest.json')).assets.filter(a=>a.path?.startsWith('apps/web/src/art/'));
const kit = JSON.parse(readFileSync('apps/web/src/art/kit/exports.json'));
assert.equal(assets.length,34+Object.keys(kit).length);
const dir = 'output/playwright/ui-01/';
mkdirSync(dir,{recursive:true});
const server = await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile:false,root:'output',build:{outDir:'ui-01-dist'},
  preview:{host:'127.0.0.1',port:4189,strictPort:true,headers:{
    'Content-Security-Policy':"default-src 'self'; style-src 'self'; img-src 'self' data:"
  }}
});
const url = 'http://127.0.0.1:4189/';
const geometry = page=>page.locator('nav button,[role=tab]').evaluateAll(nodes=>nodes.map(n=>{
  const {x,y,width,height}=n.getBoundingClientRect();
  return [x,y,width,height];
}));
try {
  for (const [engine, options] of [[chromium,{channel:'msedge',args:['--no-proxy-server']}],[firefox,{}]]) {
    const browser = await engine.launch(options);
    try {
      for (const [width,height,lang,dpr] of [[1440,900,'pl',1],[1920,1080,'en',1],[390,844,'pl',2],[390,844,'en',2]]) {
        const name = engine.name()+'-'+width+'-'+lang;
        const p = await browser.newPage({viewport:{width,height},deviceScaleFactor:dpr});
        p.setDefaultTimeout(6000);
        const errors=[], loaded=new Set();
        p.on('pageerror',e=>errors.push(e.message));
        p.on('response',r=>{if(r.status()>=400) errors.push(r.url()); else loaded.add(r.url().split('/').pop())});
        await p.goto(url+'showcase.html?lang='+lang,{waitUntil:'domcontentloaded'});
        await p.waitForSelector('html[lang='+lang+'] .iw-nav');
        await p.waitForLoadState('load');
        const capture = suffix=>p.screenshot({path:dir+name+suffix+'.png',fullPage:true});
        await capture('');
        console.log(name);
        for(const [id,a] of Object.entries(kit)) assert.equal(loaded.has(id+'.webp'),!a.density||a.density===dpr,id);
        assert(!loaded.has('credits--hud--96w.webp'),'Hidden gallery downloaded early');
        if(width===1440){
          const texture = await p.screenshot({clip:{x:0,y:0,width:512,height:16}});
          const band = left=>sharp(texture).extract({left,top:0,width:256,height:16}).raw().toBuffer();
          const a=await band(0), b=await band(256);
          assert(a.every((v,i)=>Math.abs(v-b[i])<=2) && new Set(a).size>4);
          for(const a of assets){
            const r = await p.request.get(url+'assets/'+a.path.split('/').pop());
            assert.equal(createHash('sha256').update(await r.body()).digest('hex'),a.sha256);
          }
          await p.evaluate(async kit=>{
            for(const [id,a] of Object.entries(kit)){
              const img=new Image();
              img.src='/assets/'+id+'.webp';
              await img.decode();
              const [w,h]=a.runtime_size_px;
              if(img.width!==w||img.height!==h) throw Error(id);
              if(id==='ui_panel_frame'){
                const c=document.createElement('canvas');
                c.width=w;c.height=h;
                const ctx=c.getContext('2d');
                ctx.drawImage(img,0,0);
                if(ctx.getImageData(w/2,h/2,1,1).data[3]) throw Error('opaque center');
              }
            }
            if(!getComputedStyle(document.body).backgroundSize.includes('256px') ||
              !getComputedStyle(document.body).backgroundRepeat.includes('repeat')) throw Error('texture');
            if(getComputedStyle(document.querySelector('.iw-frost')).pointerEvents!=='none') throw Error('overlay');
          },kit);
        }
        await p.evaluate(axe.source);
        const violations=await p.evaluate(async()=> (await window.axe.run()).violations.map(v=>[v.id,v.nodes[0].failureSummary]));
        if(violations.length) console.log(violations);
        const before=await geometry(p);
        await p.locator('nav button').last().click();
        assert.deepEqual(await geometry(p),before);
        const tabs=p.getByRole('tab');
        await tabs.first().focus();
        await p.keyboard.press('ArrowRight');
        assert.equal(await tabs.last().getAttribute('aria-selected'),'true');
        assert(await tabs.last().evaluate(n=>n.matches(':focus-visible')));
        assert.deepEqual(await geometry(p),before);
        await p.locator('.icons img').evaluateAll(nodes=>Promise.all(nodes.map(n=>n.decode())));
        await capture('-icons');
        await p.keyboard.press('Home');
        const actions=p.locator('.iw-primary');
        assert(await actions.last().isDisabled());
        await actions.first().click();
        await actions.last().click();
        assert(await actions.last().isDisabled());
        await p.locator('header button[aria-pressed=false]').click();
        await p.waitForSelector('html[lang='+(lang==='pl'?'en':'pl')+']');
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth &&
          [...document.querySelectorAll('button,.iw-resource')].every(n=>n.scrollWidth<=n.clientWidth+1)));
        assert.deepEqual(errors,[]);
        assert.deepEqual(violations,[]);
        await p.close();
      }
    } finally {await browser.close()}
  }
} finally {server.httpServer.close()}
