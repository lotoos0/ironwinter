// Private UI-03A sprite exports. Run at repository root with the approved R9–R17 sources.
import sharp from 'sharp';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import assert from 'node:assert/strict';

const dest='apps/web/src/city-trial';
const layout=JSON.parse(readFileSync(dest+'/anchors.json'));
const digest=b=>createHash('sha256').update(b).digest('hex');
const sources=[
 ['oil_derrick','Izometryczna platforma wydobycia ropy w śniegu',.51,.765],
 ['steelworks','Izometryczne stalownie w zimowej scenerii',.50,.765],
 ['coal_mine','Pyszna kopalnia węgla pod śniegiem',.50,.765],
 ['refinery','Zaśnieżona rafineria przemysłowa w izometrii',.50,.765],
 ['greenhouse','Zimowa dieslowska szklarnia przemysłowa',.50,.69],
 ['generator','Zimowa elektrownia z neonowym reaktorem',.50,.70],
 ['iron_mine','Zimowa kopalnia żelaza przemysłowego',.50,.69],
 ['workshop','Zimowy warsztat mechaniczny w stylu dieselpunk',.50,.69],
 ['command_center','Заснеженная военная штаб-квартира',.50,.72]
];
const registry=JSON.parse(readFileSync('assets/manifest.json'));
const sprites={};
mkdirSync(dest+'/sprites',{recursive:true});
let css='/* Generated geometry from anchors.json and measured PNGs */\n';
const percent=(value,base)=>(value*100/base).toFixed(5)+'%';
const [width,height]=layout.viewport;
for(const {number,x,y} of layout.plots){
  const [w,h]=number===0?layout.generatorFootprint:layout.footprint;
  css+='.trial-lot[data-plot="'+number+'"] { left:'+percent(x-w/2,width)+'; top:'+percent(y-h/2,height)+
    '; width:'+percent(w,width)+'; height:'+percent(h,height)+'; --depth:'+y+'; }\n';
}
for(const [i,[id,name,px,py]] of sources.entries()){
  const source='design/references/build/'+name+'.png';
  const input=readFileSync(source);
  const meta=await sharp(input).metadata();
  assert(meta.hasAlpha);
  const {data,info}=await sharp(input).trim({threshold:8}).png().toBuffer({resolveWithObject:true});
  const footprint=id==='generator'?layout.generatorFootprint:layout.footprint;
  const [w,h]=footprint;
  const sprite=sprites[id]={reference:'R'+(i+9),source,sourceSize:[meta.width,meta.height],sha256:digest(input),
    trim:[-info.trimOffsetLeft,-info.trimOffsetTop,info.width,info.height],pivot:[px,py],footprint,
    render:[w,w*info.height/info.width],files:[]};
  // Position by the ground plane, independent of roof height. Include the 1/64-width gutter.
  css+='.trial-lot img[data-building="'+id+'"] { width:103.225806%; left:'+percent(.5-px-1/62,1)+
    '; top:'+percent(h/2-(py*sprite.render[1]+w/62),h)+'; }\n';
  for(const size of [256,512,1024]){
    const path=dest+'/sprites/'+id+'--city--'+size+'w.webp';
    const pad=size/64;
    assert(info.width>=size-2*pad);
    const bytes=await sharp(data).resize({width:size-2*pad}).extend({top:pad,bottom:pad,left:pad,right:pad,background:'#00000000'})
      .webp({quality:90,alphaQuality:100,effort:5}).toBuffer();
    const m=await sharp(bytes).metadata();
    assert(m.hasAlpha && m.width===size);
    writeFileSync(path,bytes);
    const record={id:'city-'+id+'-'+size,path,provenance:source,source_sha256:sprite.sha256,sha256:digest(bytes),
      license:'Distribution rights pending owner confirmation',attribution:null,status:'internal-review'};
    registry.assets=registry.assets.filter(a=>a.id!==record.id);
    registry.assets.push(record);
    sprite.files.push({width:size,height:m.height,pad,bytes:bytes.length});
  }
}
writeFileSync(dest+'/sprites.json',JSON.stringify(sprites,null,2)+'\n');
writeFileSync(dest+'/geometry.css',css);
writeFileSync('assets/manifest.json',JSON.stringify(registry,null,2)+'\n');
console.log('Prepared',Object.keys(sprites).length,'building families');
