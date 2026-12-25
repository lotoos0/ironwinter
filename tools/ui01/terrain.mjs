import sharp from 'sharp';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const root='apps/web/src/city-trial';
const layout=JSON.parse(readFileSync(root+'/anchors.json'));
const [width,height]=layout.viewport;
const hash=data=>createHash('sha256').update(data).digest('hex');
const manifest=JSON.parse(readFileSync('assets/manifest.json'));
mkdirSync(root+'/terrain',{recursive:true});
for(const [version,expected] of [
  [1,'422e61954a160ed9450665070a5e4d50501ea04c2c0f97880b3f5c36f7ee61d1'],
  [2,'13ccd82dfed8eafc01ed3789e173733719d1655e014fb96e5cfdd8b15c5c4f77']
]){
  const file='design/references/city_terrain_base'+(version===2?'_v2':'')+'.png';
  const original=readFileSync(file);
  const sourceHash=hash(original);
  assert.equal(sourceHash,expected);
  const source=await sharp(original).metadata();
  for(const density of [1,2]){
    const suffix=version===2?'-v2':'';
    const id='city-terrain-base'+suffix+'-'+density+'x';
    const path=root+'/terrain/terrain'+suffix+'--'+density+'x.webp';
    const raw=await sharp(original).resize(width*density,height*density,{fit:version===2?'inside':'cover',position:'centre',withoutEnlargement:true})
      .raw().toBuffer({resolveWithObject:true});
    const {data,info}=raw;
    const bytes=await sharp(data,{raw:info}).webp({quality:90,effort:6,smartSubsample:true}).toBuffer();
    const decoded=await sharp(bytes).raw().toBuffer();
    assert.equal(decoded.length,data.length);
    assert(info.width<=source.width && info.height<=source.height);
    const mse=decoded.reduce((sum,v,i)=>sum+(v-data[i])**2,0)/data.length;
    console.log(id,info.width,info.height,bytes.length,'RGB PSNR',10*Math.log10(255**2/mse));
    writeFileSync(path,bytes);
    manifest.assets=manifest.assets.filter(a=>a.id!==id);
    manifest.assets.push({id,path,provenance:file,source_sha256:sourceHash,sha256:hash(bytes),
      width:info.width,height:info.height,bytes:bytes.length,encoding:'webp-q90',density,
      license:'Distribution rights pending owner confirmation',attribution:null,status:'internal-review'});
  }
  if(version===2)continue;

  // Fit the snow border independently of rendering. Search for the strongest light-to-dark
  // transition across all four sides. Fitted coordinates never feed the renderer.
  const gray=await sharp(original).resize(width,height,{fit:'cover'}).greyscale().blur(2).raw().toBuffer();
  function score(x,y,a,b){
    let sum=0;
    for(let i=1;i<20;i++)for(const sx of [-1,1])for(const sy of [-1,1]){
      const u=Math.round(x+sx*a*i/20),v=Math.round(y+sy*b*(1-i/20));
      if(u<0 || u>=width)return -Infinity;
      sum+=gray[(v-sy*5)*width+u]-gray[(v+sy*5)*width+u];
    }
    return sum/76;
  }
  const rows=['plot,anchor_x,anchor_y,estimated_x,estimated_y,dx,dy,estimated_width,estimated_height,footprint_covered_pct'];
  for(const p of layout.plots){
    const [w,h]=p.number===0?layout.generatorFootprint:layout.footprint;
    let best=-Infinity,fit;
    for(let x=p.x-30;x<=p.x+30;x+=2)for(let y=p.y-56;y<=p.y+12;y+=2)
      for(let a=w/2-16;a<=w/2+16;a+=4)for(let b=h/2-12;b<=h/2+12;b+=2){
        const s=score(x,y,a,b);
        if(s>best){best=s;fit={x,y,a,b}}
      }
    const {x,y,a,b}=fit;
    let covered=0,total=0;
    for(let i=p.x-w/2+.5;i<p.x+w/2;i++)for(let j=p.y-h/2+.5;j<p.y+h/2;j++){
      if(Math.abs(i-p.x)/(w/2)+Math.abs(j-p.y)/(h/2)>1)continue;
      total++;
      if(Math.abs(i-x)/a+Math.abs(j-y)/b<=1)covered++;
    }
    rows.push([p.number,p.x,p.y,x,y,x-p.x,y-p.y,2*a,2*b,Math.round(100*covered/total)].join(','));
  }
  writeFileSync('docs/ui/ui-03b1-alignment.csv',rows.join('\n')+'\n');
}
writeFileSync('assets/manifest.json',JSON.stringify(manifest,null,2)+'\n');
