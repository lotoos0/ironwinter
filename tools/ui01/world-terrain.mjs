// UI-04E.1: builds the world map terrain prototype files from the private source images.
// Run from the repository root: node tools/ui01/world-terrain.mjs
// Reads  design/references/{frozen_plains,iron_mountains}--source.png (1254 x 1254, private, gitignored)
// Writes apps/web/src/game/world-map/terrain/ (gitignored) and updates the three manifest entries.
import sharp from 'sharp';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';


// Minimal VP8L (lossless WebP) encoder: literals only, no transforms, no colour cache.
// Used so the mask sheet keeps white RGB under fully transparent pixels, which sharp's encoder clears.
class BW{constructor(){this.bytes=[];this.cur=0;this.n=0;}
  put(v,n){for(let i=0;i<n;i++){this.cur|=((v>>i)&1)<<this.n;if(++this.n===8){this.bytes.push(this.cur);this.cur=0;this.n=0;}}}
  done(){if(this.n)this.bytes.push(this.cur);return Buffer.from(this.bytes);}}

function lengths(freq,limit){
  const syms=[...freq.keys()].filter(s=>freq.get(s)>0);
  if(syms.length===1)return new Map([[syms[0],0]]);
  // package-merge style via simple Huffman with depth limit by retrying with flattened counts
  let f=new Map(syms.map(s=>[s,freq.get(s)]));
  for(;;){
    const nodes=syms.map(s=>({w:f.get(s),s,l:null,r:null}));
    while(nodes.length>1){nodes.sort((a,b)=>b.w-a.w||0);const a=nodes.pop(),b=nodes.pop();nodes.push({w:a.w+b.w,l:a,r:b});}
    const len=new Map();let maxd=0;
    (function walk(n,d){if(n.s!==undefined){len.set(n.s,d);maxd=Math.max(maxd,d);}else{walk(n.l,d+1);walk(n.r,d+1);}})(nodes[0],0);
    if(maxd<=limit)return len;
    for(const s of syms)f.set(s,Math.ceil(f.get(s)/2));
  }
}
function canonical(len){
  const maxLen=Math.max(0,...len.values());
  const bl=new Array(maxLen+1).fill(0);for(const l of len.values())if(l>0)bl[l]++;
  const next=new Array(maxLen+1).fill(0);let code=0;
  for(let b=1;b<=maxLen;b++){code=(code+bl[b-1])<<1;next[b]=code;}
  const codes=new Map();
  for(const s of [...len.keys()].sort((a,b)=>a-b)){const l=len.get(s);if(!l)continue;let c=next[l]++,r=0;for(let i=0;i<l;i++)r|=((c>>i)&1)<<(l-1-i);codes.set(s,[r,l]);}
  return codes;
}
const CL_ORDER=[17,18,0,1,2,3,4,5,16,6,7,8,9,10,11,12,13,14,15];
function writePrefix(bw,len,alphabet){
  const used=[...len.entries()];
  if(used.length<=2&&used.every(([s])=>s<=255)){
    bw.put(1,1);bw.put(used.length-1,1);
    const [s0]=used[0];const eight=s0>1;bw.put(eight?1:0,1);bw.put(s0,eight?8:1);
    if(used.length===2)bw.put(used[1][0],8);
    return canonical(len);
  }
  bw.put(0,1);
  const seq=[];for(let s=0;s<alphabet;s++)seq.push(len.get(s)||0);
  while(seq.length>1&&seq[seq.length-1]===0)seq.pop();
  const freq=new Map();for(const v of seq)freq.set(v,(freq.get(v)||0)+1);
  const clLen=lengths(freq,7);
  let num=19;while(num>4&&clLen.get(CL_ORDER[num-1])===undefined)num--;
  bw.put(num-4,4);
  const single=clLen.size===1;for(let i=0;i<num;i++)bw.put(single?(clLen.has(CL_ORDER[i])?1:0):(clLen.get(CL_ORDER[i])||0),3);
  bw.put(1,1);
  const nbits=Math.max(1,Math.ceil(Math.log2(Math.max(1,seq.length-2))));
  const lnb=Math.max(0,Math.ceil((nbits-2)/2));
  bw.put(lnb,3);bw.put(seq.length-2,2+2*lnb);
  const clCodes=canonical(clLen);
  for(const v of seq){if(clLen.get(v)===0)continue;const [c,l]=clCodes.get(v);bw.put(c,l);}
  return canonical(len);
}
function encodeVP8L(rgba,w,h){
  const n=w*h;const ch=[new Uint8Array(n),new Uint8Array(n),new Uint8Array(n),new Uint8Array(n)];
  for(let i=0;i<n;i++){ch[0][i]=rgba[i*4+1];ch[1][i]=rgba[i*4];ch[2][i]=rgba[i*4+2];ch[3][i]=rgba[i*4+3];} // G,R,B,A
  const alphabets=[280,256,256,256,40];
  const lens=ch.map((a,k)=>{const f=new Map();for(const v of a)f.set(v,(f.get(v)||0)+1);return lengths(f,15);});
  lens.push(new Map([[0,0]]));
  const bw=new BW();
  bw.put(0x2f,8);bw.put(w-1,14);bw.put(h-1,14);bw.put(1,1);bw.put(0,3);
  bw.put(0,1); // no transform
  bw.put(0,1); // no colour cache
  bw.put(0,1); // no meta prefix
  const codes=lens.map((l,k)=>writePrefix(bw,l,alphabets[k]));
  const emit=(k,v)=>{const l=lens[k].get(v);if(!l)return;const [c,n]=codes[k].get(v);bw.put(c,n);};
  for(let i=0;i<n;i++){emit(0,ch[0][i]);emit(1,ch[1][i]);emit(2,ch[2][i]);emit(3,ch[3][i]);}
  const data=bw.done();
  const chunk=Buffer.alloc(8+data.length+(data.length&1));
  chunk.write('VP8L',0);chunk.writeUInt32LE(data.length,4);data.copy(chunk,8);
  const riff=Buffer.alloc(12);riff.write('RIFF',0);riff.writeUInt32LE(4+chunk.length,4);riff.write('WEBP',8);
  return Buffer.concat([riff,chunk]);
}


const out='apps/web/src/game/world-map/terrain';
const N=1024;            // output period; the sources are 1254 px, so 230 px serve as overlap
const OVERLAP=230;
const FEATHER=3;         // half-width of the linear feather across the minimum-error cut, px
const QUALITY={frozen_plains:80,iron_mountains:75};
const sources=[
  {name:'frozen_plains',sha:'e97c30a25d8695443e19a71f41f117a533a7a01730555807d55399d2aa2f6ec0',target:[0xA9,0xBC,0xC9],knee:205,keep:0.5},
  {name:'iron_mountains',sha:'3d9af28afa7cea067d1237372408f56ade24f530cc09a01bae24734de4a3eddb',target:[0x4B,0x5A,0x66]},
];
const hash=data=>createHash('sha256').update(data).digest('hex');

async function load(file){
  const {data,info}=await sharp(file).removeAlpha().raw().toBuffer({resolveWithObject:true});
  assert.equal(info.width,1254); assert.equal(info.height,1254);
  return {d:Float64Array.from(data),w:info.width,h:info.height};
}
const transpose=im=>{
  const o={d:new Float64Array(im.d.length),w:im.h,h:im.w};
  for(let y=0;y<im.h;y++)for(let x=0;x<im.w;x++)for(let c=0;c<3;c++)o.d[(x*o.w+y)*3+c]=im.d[(y*im.w+x)*3+c];
  return o;
};

// Makes an image periodic top-to-bottom with period N. Rows y and y+N overlap in the first
// OVERLAP rows. A closed minimum-error path (dynamic programming on the cylinder, steps of at
// most one row) decides per column where the output switches from the shifted rows y+N (top
// side, which continues the bottom edge) to the original rows. The switch is feathered over
// 2*FEATHER rows. No resampling.
function periodicVertical(im){
  const W=im.w;
  const at=(x,y,c)=>im.d[(y*W+x)*3+c];
  const lo=FEATHER+2,hi=OVERLAP-FEATHER-3,R=hi-lo+1;
  const cost=(x,r)=>{let s=0;for(let k=-1;k<=1;k++)for(let c=0;c<3;c++)s+=(at(x,r+k+N,c)-at(x,r+k,c))**2;return s;};
  let best=null;
  for(let s0=lo;s0<=hi;s0++){
    let prev=new Float64Array(R).fill(Infinity); prev[s0-lo]=cost(0,s0);
    const back=new Int8Array(W*R);
    for(let x=1;x<W;x++){
      const cur=new Float64Array(R);
      for(let ri=0;ri<R;ri++){
        let bc=Infinity,bp=0;
        for(let dq=-1;dq<=1;dq++){const qi=ri+dq;if(qi<0||qi>=R)continue;if(prev[qi]<bc){bc=prev[qi];bp=dq;}}
        cur[ri]=bc+cost(x,ri+lo); back[x*R+ri]=bp;
      }
      prev=cur;
    }
    for(let ri=0;ri<R;ri++)if(Math.abs(ri+lo-s0)<=1&&prev[ri]<(best?.c??Infinity))best={c:prev[ri],ri,back};
  }
  const path=new Int32Array(W);
  let ri=best.ri; path[W-1]=ri+lo;
  for(let x=W-1;x>0;x--){ri+=best.back[x*R+ri];path[x-1]=ri+lo;}
  const o={d:new Float64Array(W*N*3),w:W,h:N};
  for(let x=0;x<W;x++)for(let y=0;y<N;y++){
    const t=Math.min(1,Math.max(0,(path[x]+FEATHER-y)/(2*FEATHER)));
    for(let c=0;c<3;c++){
      const b=at(x,y,c);
      o.d[(y*W+x)*3+c]=y<OVERLAP?t*at(x,y+N,c)+(1-t)*b:b;
    }
  }
  return o;
}
const seamless=im=>transpose(periodicVertical(transpose(periodicVertical(im))));

// Per-channel shift to the target mean. Optionally compresses highlights above a knee on the
// pixel mean (the knee is re-applied after each re-centring, a few iterations).
function tone(im,target,knee,keep){
  const n=im.w*im.h,d=im.d;
  const means=()=>[0,1,2].map(c=>{let s=0;for(let i=0;i<n;i++)s+=d[i*3+c];return s/n;});
  const centre=()=>{const m=means();for(let i=0;i<n;i++)for(let c=0;c<3;c++)d[i*3+c]+=target[c]-m[c];};
  for(let it=0;it<(knee?6:1);it++){
    centre();
    if(!knee)break;
    for(let i=0;i<n;i++){
      const L=(d[i*3]+d[i*3+1]+d[i*3+2])/3;
      if(L>knee){const f=(knee+(L-knee)*keep)/L;for(let c=0;c<3;c++)d[i*3+c]*=f;}
    }
  }
  if(knee)centre();
  for(let i=0;i<d.length;i++)d[i]=Math.min(255,Math.max(0,d[i]));
  return im;
}
const toBytes=im=>Uint8Array.from(im.d,v=>Math.round(v));

// 16 corner masks, 4 x 4 frames of 128 px pitch: 120 px content plus 4 px extrusion on each side.
// Frame index = TL*1 + TR*2 + BR*4 + BL*8 of the four tiles around the corner. Each frame is
// centred on a tile corner and spans half a tile in every direction, so neighbouring frames meet
// at the middle of a tile edge. The higher biome keeps its own quadrants at alpha 255 and spills
// outward only.
// One continuous signed Euclidean distance field gives round outer corners and, blurred, smooth
// inner-corner fillets. A continuous 2D noise offset is then added to that field.
// The offset tapers to one fixed value near every frame border, giving all compatible frames
// the same crossing point and profile.
// Diagonals (5, 10): the smoothed field joins the two higher tiles through a neck with fillets.
const MASK=120,PITCH=128,PAD=4;
const smooth=x=>{x=Math.min(1,Math.max(0,x));return x*x*(3-2*x);};
const QUAD_BIT=[1,2,4,8]; // TL, TR, BR, BL
function lattice(x,y,seed){
  let h=Math.imul(x,374761393)^Math.imul(y,668265263)^Math.imul(seed,1442695041);
  h=Math.imul(h^(h>>>13),1274126177);h^=h>>>16;
  return (h>>>0)/4294967295*2-1;
}
function noise(x,y,seed){
  const ix=Math.floor(x),iy=Math.floor(y),fx=x-ix,fy=y-iy;
  const fade=t=>t*t*t*(t*(t*6-15)+10),sx=fade(fx),sy=fade(fy);
  const lerp=(a,b,t)=>a+(b-a)*t;
  return lerp(
    lerp(lattice(ix,iy,seed),lattice(ix+1,iy,seed),sx),
    lerp(lattice(ix,iy+1,seed),lattice(ix+1,iy+1,seed),sx),sy);
}

// Three separable box blurs approximate a Gaussian blur of the distance field.
function blurDistance(field,W,radius){
  let a=field,b=new Float64Array(a.length);
  for(let pass=0;pass<3;pass++){
    for(let axis=0;axis<2;axis++){
      for(let line=0;line<W;line++){
        const index=t=>axis===0?line*W+t:t*W+line;
        const at=t=>a[index(Math.min(W-1,Math.max(0,t)))];
        let sum=0;
        for(let t=-radius;t<=radius;t++)sum+=at(t);
        for(let t=0;t<W;t++){
          b[index(t)]=sum/(2*radius+1);
          sum+=at(t+radius+1)-at(t-radius);
        }
      }
      [a,b]=[b,a];
    }
  }
  return a;
}

// Soft edge: alpha goes from 1 to 0 over 2*HALF around the contour.
const HALF=0.017;
function maskSheet(){
  const S=512,rgba=new Uint8Array(S*S*4).fill(255);
  const E=36,W=MASK+2*E;
  for(let idx=0;idx<16;idx++){
    const ox=(idx%4)*PITCH+PAD,oy=Math.floor(idx/4)*PITCH+PAD;
    let field=new Float64Array(W*W),gradient=new Float64Array(W*W);
    const count=QUAD_BIT.filter(b=>idx&b).length;
    if(idx!==0&&idx!==15){
      for(let j=-E;j<MASK+E;j++)for(let i=-E;i<MASK+E;i++){
        const u=(i+0.5)/MASK-0.5,v=(j+0.5)/MASK-0.5;
        let inside=Infinity,outside=Infinity;
        for(let q=0;q<4;q++){
          const dx=q===0||q===3?Math.max(u,0):Math.max(-u,0);
          const dy=q<2?Math.max(v,0):Math.max(-v,0);
          const d=Math.hypot(dx,dy);
          if(idx&QUAD_BIT[q])outside=Math.min(outside,d);
          else inside=Math.min(inside,d);
        }
        field[(j+E)*W+i+E]=outside===0?-inside:outside;
      }
      // Outward level sets of one quadrant are already round arcs. Other shapes are blurred
      // to turn their inner corners into smooth fillets.
      if(count!==1)field=blurDistance(field,W,5);
      for(let j=-E;j<MASK+E;j++)for(let i=-E;i<MASK+E;i++){
        const u=(i+0.5)/MASK-0.5,v=(j+0.5)/MASK-0.5;
        // Exactly zero in the last two pixels at every frame border.
        const margin=2/MASK;
        const taper=smooth((0.5-Math.abs(u)-margin)/0.18)*smooth((0.5-Math.abs(v)-margin)/0.18);
        const n=0.82*noise(u*2.6+3.37,v*3.0+7.11,15)
               +0.18*noise(u*5.2+11.73,v*4.68+2.29,1015);
        let local=0.066+0.044*Math.tanh(2.2*n);
        // The offset varies smoothly around the shared corner according to the frame's shape.
        const corner=Math.exp(-(u*u+v*v)/(0.17*0.17));
        if(count===1)local+=(0.109-local)*0.85*corner;
        else if(count===3||idx===5||idx===10)local+=(0.045-local)*0.35*corner;
        field[(j+E)*W+i+E]-=0.070+taper*(local-0.070);
      }
      // Keep the soft transition evenly wide where the offset increases the field gradient.
      for(let j=1;j<W-1;j++)for(let i=1;i<W-1;i++){
        const p=j*W+i;
        gradient[p]=Math.hypot(field[p+1]-field[p-1],field[p+W]-field[p-W])*MASK/2;
      }
      gradient=blurDistance(gradient,W,2);
    }
    for(let j=0;j<MASK;j++)for(let i=0;i<MASK;i++){
      const u=(i+0.5)/MASK-0.5,v=(j+0.5)/MASK-0.5;
      const q=v<0?(u<0?0:1):(u<0?3:2);
      let a=idx===15?1:0;
      if(idx&QUAD_BIT[q])a=1;
      else if(idx!==0){
        const p=(j+E)*W+i+E;
        const taper=smooth((0.5-Math.abs(u)-3/MASK)/0.08)*smooth((0.5-Math.abs(v)-3/MASK)/0.08);
        const scale=1+taper*(Math.max(gradient[p],1)-1);
        a=1-smooth((field[p]/scale+HALF)/(2*HALF));
      }
      rgba[((oy+j)*S+ox+i)*4+3]=Math.round(a*255);
    }
  }
  // Extrusion: repeat the nearest content edge pixel into the 4 px border of each frame.
  for(let fy=0;fy<4;fy++)for(let fx=0;fx<4;fx++)for(let j=-PAD;j<MASK+PAD;j++)for(let i=-PAD;i<MASK+PAD;i++){
    if(i>=0&&i<MASK&&j>=0&&j<MASK)continue;
    const ci=Math.min(MASK-1,Math.max(0,i)),cj=Math.min(MASK-1,Math.max(0,j));
    rgba[((fy*PITCH+PAD+j)*S+fx*PITCH+PAD+i)*4+3]=rgba[((fy*PITCH+PAD+cj)*S+fx*PITCH+PAD+ci)*4+3];
  }
  return rgba;
}

mkdirSync(out,{recursive:true});
const manifest=JSON.parse(readFileSync('assets/manifest.json'));
const entries=[];
for(const s of sources){
  const file='design/references/'+s.name+'--source.png';
  const original=readFileSync(file);
  assert.equal(hash(original),s.sha,file+' hash mismatch');
  const im=tone(seamless(await load(file)),s.target,s.knee,s.keep);
  const bytes=await sharp(toBytes(im),{raw:{width:N,height:N,channels:3}})
    .webp({quality:QUALITY[s.name],effort:6,smartSubsample:true}).toBuffer();
  const path=out+'/'+s.name+'--base--1024.webp';
  writeFileSync(path,bytes);
  console.log(path,bytes.length,hash(bytes));
  entries.push({id:'world-terrain-'+s.name.replace('_','-')+'-base',path,
    provenance:file+'; AI-generated via OpenAI ChatGPT for IRONWINTER',source_sha256:s.sha,sha256:hash(bytes),
    width:N,height:N,bytes:bytes.length,encoding:'webp-q'+QUALITY[s.name],
    license:'Awaiting owner approval of this processed file. Source generated with OpenAI ChatGPT for IRONWINTER; subject to third-party rights and applicable law; no exclusive copyright is claimed.',
    attribution:null,status:'internal-review',origin:'AI-generated (OpenAI ChatGPT)'});
}
{
  const rgba=maskSheet();
  // sharp's lossless encoder clears RGB where alpha is 0, so the sheet is written by the small VP8L encoder below.
  const bytes=encodeVP8L(rgba,512,512);
  const dec=await sharp(bytes).ensureAlpha().raw().toBuffer();
  assert(dec.equals(Buffer.from(rgba)),'mask sheet does not decode to the drawn pixels');
  const path=out+'/terrain-masks--512.webp';
  writeFileSync(path,bytes);
  console.log(path,bytes.length,hash(bytes));
  entries.push({id:'world-terrain-masks',path,
    provenance:'Drawn by tools/ui01/world-terrain.mjs for IRONWINTER; script-generated project work, no source image',
    sha256:hash(bytes),width:512,height:512,bytes:bytes.length,encoding:'webp-lossless',
    license:'Project work awaiting owner approval of this file; no exclusive copyright is claimed.',
    attribution:null,status:'internal-review',origin:'Script-generated (IRONWINTER project)'});
}
for(const e of entries){
  manifest.assets=manifest.assets.filter(a=>a.id!==e.id);
  manifest.assets.push(e);
}
writeFileSync('assets/manifest.json',JSON.stringify(manifest,null,2)+'\n');
