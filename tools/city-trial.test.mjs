import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,readdirSync} from 'node:fs';

const json=path=>JSON.parse(readFileSync(path));
const scene=json('apps/web/src/city-trial/anchors.json');
const sprites=json('apps/web/src/city-trial/sprites.json');
const catalogs=readdirSync('game-data').filter(f=>/^catalog-v\d+\.json$/.test(f));
const [cx,cy]=scene.origin;
const [width,height]=scene.viewport;
const size=p=>p.number===0?scene.generatorFootprint:scene.footprint;

test('city trial respects the twelve server plot IDs and heat bands',()=>{
  assert.deepEqual(scene.plots.map(p=>p.number).sort((a,b)=>a-b),Array.from({length:12},(_,i)=>i));
  for (const p of scene.plots){
    const distance=Math.hypot(p.x-cx,(p.y-cy)/scene.compression);
    assert.equal(p.ring,1+Math.floor(p.number/4));
    assert.equal(scene.ringRadii.findIndex(r=>r>=distance)+1,p.ring);
    const [w,h]=size(p);
    assert(p.x>=w/2 && p.x+w/2<=width && p.y>=h/2 && p.y+h/2<=height);
    for(const q of scene.plots.filter(q=>q.number<p.number)){
      const [qw,qh]=size(q);
      assert(Math.abs(p.x-q.x)>=(w+qw)/2 || Math.abs(p.y-q.y)>=(h+qh)/2,
        'ground collision '+p.number+' / '+q.number);
    }
  }
});

const expansion=json('apps/web/src/city-trial/expansion.json');
const study=scene.plots.map(p=>({...p,study:p.study??expansion[p.number]}));
test('study covers twelve registered buildings and fits each trimmed silhouette',()=>{
  assert.equal(Object.keys(sprites).length,24);
  assert.deepEqual(study.map(p=>p.study).filter(Boolean).sort(),Object.keys(sprites).filter(k=>Number(sprites[k].reference.slice(1))<=20).sort());
  assert.equal(sprites.generator.reference,'R14');
  assert.equal(sprites.command_center.reference,'R17');
  for(const p of study){
    const s=sprites[p.study];
    assert.deepEqual(s.footprint,size(p));
    const [w,h]=s.render, [x,y]=s.pivot;
    assert(p.x-w*x>=0 && p.x+w*(1-x)<=width && p.y-h*y>=0 && p.y+h*(1-y)<=height);
    assert.deepEqual(s.files.map(f=>f.width),p.number===0?[320,640]:[256,512]);
    for(const f of s.files)assert(f.width-2*f.pad<=s.trim[2]);
  }
});

test('catalog union provides translated names and descriptions including art gaps',()=>{
  const locales=json('apps/web/src/locales.json');
  const ids=new Set();
  for(const file of catalogs){
    const buildings=json('game-data/'+file).buildings;
    assert(buildings.generator && buildings.command_center);
    for(const id of Object.keys(buildings)){
      ids.add(id);
      for(const lang of ['pl','en']){
        const dict=locales[lang].translation;
        assert(dict.buildings[id] && dict.buildingDescriptions[id],id);
      }
    }
  }
  for(const id of Object.keys(sprites))assert(ids.has(id));
  assert.equal([...ids].filter(id=>!Object.hasOwn(sprites,id)).length,0);
});

test('expansion fits all variable lots including transparent gutters',()=>{
  for(const id of Object.keys(sprites).filter(k=>Number(sprites[k].reference.slice(1))>=18)){
    const s=sprites[id];
    const [w,h]=s.render, [x,y]=s.pivot;
    if(s.foundation){
      const [left,top,fw,fh]=s.foundation;
      assert.equal(left+fw/2,s.trim[0]+x*s.trim[2]);
      assert.equal(top+fh/2,s.trim[1]+y*s.trim[3]);
    }
    assert(w<=scene.footprint[0]);
    for(const f of s.files){
      const pad=w*f.pad/(f.width-2*f.pad);
      for(const p of study.slice(2)){
        assert(p.x-w*x>=pad && p.x+w*(1-x)<=width-pad);
        assert(p.y-h*y>=pad && p.y+h*(1-y)<=height-pad);
      }
    }
  }
});

test('city manifest links every registered source and both runtime densities',()=>{
  const config=json('tools/ui01/buildings.json');
  const registry=json('assets/manifest.json').assets.filter(a=>a.path.includes('/city-trial/sprites/'));
  assert.equal(registry.length,48);
  assert.deepEqual(Object.keys(config).sort(),Object.keys(sprites).sort());
  assert.equal(new Set(Object.values(sprites).map(s=>s.sha256)).size,24);
  for(const [id,s] of Object.entries(sprites)){
    assert.equal(s.source,config[id].source);
    assert.deepEqual(s.selection,s.footprint);
    assert.deepEqual(s.files.map(f=>f.width),id==='generator'?[320,640]:[256,512]);
    for(const f of s.files){
      const asset=registry.find(a=>a.id==='city-'+id+'-'+f.width);
      assert.equal(asset.sha256,f.sha256);
      assert.equal(asset.source_sha256,s.sha256);
      assert.equal(asset.path,'apps/web/src/city-trial/sprites/'+f.name);
    }
  }
});

test('winter loop reaches every lot from the generator without orphan junctions',()=>{
  const {junctions,routes}=json('apps/web/src/city-trial/paths.json');
  const graph=new Map();
  function connect(a,b){
    if(!graph.has(a))graph.set(a,new Set());
    graph.get(a).add(b);
  }
  for(const route of routes){
    for(const node of route){
      const xy=typeof node==='string'?junctions[node]:node;
      if(typeof xy==='number')assert(scene.plots.some(p=>p.number===xy));
      else assert(xy[0]>0 && xy[0]<width && xy[1]>0 && xy[1]<height);
    }
    const ids=route.filter(n=>!Array.isArray(n));
    ids.slice(1).forEach((n,i)=>{connect(ids[i],n);connect(n,ids[i])});
  }
  const reached=new Set([0]);
  for(const id of reached)for(const next of graph.get(id))reached.add(next);
  for(const {number} of scene.plots)assert(reached.has(number));
  for(const name of Object.keys(junctions))assert(reached.has(name) && graph.get(name).size>=2);
});
