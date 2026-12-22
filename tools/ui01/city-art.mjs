// Private city sprite exports. Run at repository root with owner PNGs.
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
 ['command_center','Заснеженная военная штаб-квартира',.50,.72],
 // Measured base rectangles in original pixels. Widths are logical board units.
 ['warehouse','warehouse',0,0,[81,717,1098,335],178],
 ['power_plant','power_plant',0,0,[113,734,1011,422],166],
 ['guard_tower','guard_tower',0,0,[239,890,766,297],110]
];
async function cleanEdges(input){
  const {data,info}=await sharp(input).raw().toBuffer({resolveWithObject:true});
  const out=Buffer.from(data);
  let dust=0,fringe=0;
  for(let i=0;i<data.length;i+=4){
    const alpha=data[i+3];
    if(alpha>=96 || !alpha)continue;
    const x=i/4%info.width,y=Math.floor(i/4/info.width);
    let nearest=-1,distance=Infinity,connected=false;
    for(let dy=-2;dy<=2;dy++)for(let dx=-2;dx<=2;dx++){
      if(x+dx<0||x+dx>=info.width||y+dy<0||y+dy>=info.height)continue;
      const j=i+4*(dy*info.width+dx);
      if(data[j+3]>=32)connected=true;
      const d=dx*dx+dy*dy;
      if(data[j+3]>=160 && d<distance){nearest=j;distance=d}
    }
    if(!connected && alpha<=8){out.fill(0,i,i+4);dust++;continue}
    if(nearest<0)continue;
    const white=Math.min(data[i],data[i+1],data[i+2])>220 &&
      Math.max(data[nearest],data[nearest+1],data[nearest+2])<180;
    const green=data[i+1]-Math.max(data[i],data[i+2])>15;
    if(white||green){data.copy(out,i,nearest,nearest+3);fringe++}
  }
  return {image:sharp(out,{raw:info}),dust,fringe};
}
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
for(const [i,[id,name,pivotX,pivotY,foundation,target]] of sources.entries()){
  const source='design/references/'+(foundation?'':'build/')+name+'.png';
  const input=readFileSync(source);
  const meta=await sharp(input).metadata();
  assert(meta.hasAlpha);
  const {image,dust,fringe}=foundation?await cleanEdges(input):{image:sharp(input)};
  const {data,info}=await image.trim({threshold:8}).png().toBuffer({resolveWithObject:true});
  const footprint=id==='generator'?layout.generatorFootprint:layout.footprint;
  const [w,h]=footprint;
  const px=foundation?(foundation[0]+foundation[2]/2+info.trimOffsetLeft)/info.width:pivotX;
  const py=foundation?(foundation[1]+foundation[3]/2+info.trimOffsetTop)/info.height:pivotY;
  const rendered=foundation?target*info.width/foundation[2]:w;
  const sprite=sprites[id]={reference:'R'+(i+9),source,sourceSize:[meta.width,meta.height],sha256:digest(input),
    trim:[-info.trimOffsetLeft,-info.trimOffsetTop,info.width,info.height],pivot:[px,py],footprint,
    render:[rendered,rendered*info.height/info.width],foundation,dust,fringe,files:[]};
  if(foundation){
    // Keep the solid front edge within the projected diamond, including snow.
    const alpha=await sharp(data).extractChannel('alpha').raw().toBuffer();
    const scale=rendered/info.width;
    assert(alpha.every((v,n)=>v<=128 ||
      (Math.floor(n/info.width)-py*info.height+Math.abs(n%info.width-px*info.width)*h/w)*scale<=h/2),id);
  }
  // Position by the ground plane, independent of roof height. Include the 1/64-width gutter.
  const cssWidth=foundation?percent(rendered*64/62,w):'103.225806%';
  css+='.trial-lot img[data-building="'+id+'"] { width:'+cssWidth+'; left:'+percent(w/2-(px+1/62)*rendered,w)+
    '; top:'+percent(h/2-(py*sprite.render[1]+rendered/62),h)+'; }\n';
  for(const size of [256,512,info.width>=992?1024:768]){
    const path=dest+'/sprites/'+id+'--city--'+size+'w.webp';
    const pad=size/64;
    assert(info.width>=size-2*pad);
    const bytes=await sharp(data).resize({width:size-2*pad}).extend({top:pad,bottom:pad,left:pad,right:pad,background:'#00000000'})
      .webp({quality:90,alphaQuality:100,effort:5}).toBuffer();
    const m=await sharp(bytes).metadata();
    assert(m.hasAlpha && m.width===size);
    if(foundation){
      const alpha=await sharp(bytes).extractChannel('alpha').raw().toBuffer();
      assert(alpha.some(v=>v>0 && v<255));
      assert(alpha.every((v,n)=>!v || (n%size>=pad && n%size<size-pad && n>=size*pad && n<size*(m.height-pad))));
    }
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
