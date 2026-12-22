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

test('study covers nine registered buildings and fits each trimmed silhouette',()=>{
  assert.equal(Object.keys(sprites).length,9);
  assert.deepEqual(scene.plots.map(p=>p.study).filter(Boolean).sort(),Object.keys(sprites).sort());
  assert.equal(sprites.generator.reference,'R14');
  assert.equal(sprites.command_center.reference,'R17');
  for(const p of scene.plots.filter(p=>p.study)){
    const s=sprites[p.study];
    assert.deepEqual(s.footprint,size(p));
    const [w,h]=s.render, [x,y]=s.pivot;
    assert(p.x-w*x>=0 && p.x+w*(1-x)<=width && p.y-h*y>=0 && p.y+h*(1-y)<=height);
    assert.deepEqual(s.files.map(f=>f.width),[256,512,1024]);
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
  assert.equal([...ids].filter(id=>!Object.hasOwn(sprites,id)).length,15);
});
