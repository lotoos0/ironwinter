import {readFileSync,writeFileSync,statSync} from 'node:fs';
import assert from 'node:assert/strict';
const read=path=>JSON.parse(readFileSync(path));
const assets=read('assets/manifest.json').assets.filter(a=>a.path.startsWith('apps/web/src/art/'));
const rows=['phase,browser-width-dpr,cold_art_body,cold_page_body,warm_art_body,warm_page_body,warm_art_304,mean_absolute_rgb_error,channels_over_20_percent'];
const sum=list=>list.reduce((a,b)=>a+b,0);
const bytes=assets.map(a=>statSync(a.path).size);
console.log('Library bytes',sum(bytes));
for(const phase of ['before','q90','q80','after']){
  const samples=read('output/playwright/ui-011/'+phase+'.json');
  for(const {id,cold,warm,mae,over20pct} of samples){
    const art=visit=>visit.wire.filter(r=>/\.(webp|svg)$/.test(r.path));
    assert.equal(art(cold).filter(r=>r.path.includes('/ui_') && r.status===200).length,14);
    assert.equal(warm.httpArt,0);
    if(phase==='after'){
      const frost=sum(art(cold).filter(r=>r.path.includes('ui_frost')).map(r=>r.bytes));
      console.log(id,cold.httpArt,cold.httpTotal,frost,mae,over20pct);
    }
    rows.push([phase,id,cold.httpArt,cold.httpTotal,warm.httpArt,warm.httpTotal,
      art(warm).filter(r=>r.status===304).length,mae,over20pct].join(','));
  }
}
writeFileSync('docs/ui/ui-011-transfer.csv',rows.join('\n')+'\n');
