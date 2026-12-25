// Run against a standalone production build, with the same preview policy for each comparison.
import {chromium,firefox} from 'playwright';
import {createRequire} from 'node:module';
import {mkdirSync,writeFileSync,existsSync} from 'node:fs';
import sharp from 'sharp';
import assert from 'node:assert/strict';

const [phase,build='ui-01-dist']=process.argv.slice(2);
assert.match(phase,/^[a-z0-9-]+$/);
const dir='output/playwright/ui-011/';
mkdirSync(dir,{recursive:true});
const server=await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile:false,root:'output',build:{outDir:build},preview:{host:'127.0.0.1',port:4191,strictPort:true}
});
const rows=[];
let wire=[];
server.httpServer.prependListener('request',(req,res)=>{
  let bytes=0;
  for(const method of ['write','end']){
    const original=res[method];
    res[method]=function(chunk,...rest){
      if(chunk && typeof chunk!=='function')bytes+=Buffer.byteLength(chunk);
      return original.call(this,chunk,...rest);
    };
  }
  res.on('finish',()=>wire.push({path:req.url,status:res.statusCode,bytes:res.statusCode===304?0:bytes}));
});
try {
  for(const engine of [chromium,firefox]){
    const browser=await engine.launch(engine===chromium?{channel:'msedge',args:['--no-proxy-server']}:{});
    try {
      for(const [width,height,dpr] of [[1440,900,1],[1440,900,2],[390,844,2]]){
        const id=engine.name()+'-'+width+'-'+dpr;
        const p=await browser.newPage({viewport:{width,height},deviceScaleFactor:dpr});
        const data={id};
        for(const visit of ['cold','warm']){
          wire=[];
          await p.goto('http://127.0.0.1:4191/showcase.html?lang=pl&visit='+visit,{waitUntil:'load'});
          await p.waitForSelector('.iw-nav');
          await p.waitForLoadState('networkidle');
          const stats=await p.evaluate(()=>{
            const entries=[...performance.getEntriesByType('navigation'),...performance.getEntriesByType('resource')];
            const files=entries.map(e=>({file:e.name.split('/').pop(),bytes:e.transferSize,body:e.encodedBodySize}));
            const art=files.filter(e=>/\.(webp|svg)$/.test(e.file));
            const sum=list=>list.reduce((n,e)=>n+e.bytes,0);
            const boxes={};
            for(const sel of ['.iw-logo','.iw-emblem','.iw-panel','.iw-nav','.iw-tabs button','.iw-primary','.iw-resource','.iw-slot','.iw-frost','img:not([class])','[data-icon]']){
              boxes[sel]=[...new Set(Array.from(document.querySelectorAll(sel),n=>n.offsetWidth+'x'+n.offsetHeight))];
            }
            return {total:sum(files),art:sum(art),kit:sum(art.filter(e=>e.file.startsWith('ui_'))),boxes,files};
          });
          assert(stats.files.filter(f=>f.file.startsWith('ui_')).length>=14);
          stats.wire=wire;
          stats.httpArt=wire.filter(r=>/\.(webp|svg)$/.test(r.path)).reduce((n,r)=>n+r.bytes,0);
          stats.httpTotal=wire.reduce((n,r)=>n+r.bytes,0);
          data[visit]=stats;
          if(visit==='warm') continue;
          const path=dir+phase+'-'+id+'.png';
          await p.screenshot({path,fullPage:true});
          const baseline=dir+'before-'+id+'.png';
          if(phase!=='before'&&existsSync(baseline)){
            const raw=path=>sharp(path).removeAlpha().raw().toBuffer();
            const a=await raw(baseline), b=await raw(path);
            assert.equal(a.length,b.length);
            let error=0,large=0;
            for(let i=0;i<a.length;i++){
              error+=Math.abs(a[i]-b[i]);
              if(Math.abs(a[i]-b[i])>20) large++;
            }
            data.mae=+(error/a.length).toFixed(3);
            data.over20pct=+(100*large/a.length).toFixed(3);
          }
        }
        console.log(id,data.cold.art,data.warm.art,data.cold.total,data.warm.total,data.mae,data.over20pct);
        rows.push(data);
        await p.close();
      }
    } finally {await browser.close()}
  }
  writeFileSync(dir+phase+'.json',JSON.stringify(rows,null,2));
} finally {server.httpServer.close()}
