import {useEffect,useRef} from 'react';
import layout from './anchors.json';
import paths from './paths.json';
import sprites from './sprites.json';

type Context=CanvasRenderingContext2D;
type Point=number[];
type Layer='network'|'blend'|'contact';
const [width,height]=layout.viewport;
const ratio=layout.compression;
const nodes:Record<string,Point>=paths.junctions;

function noise(seed:number){
  return ()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
}

function point(node:string|number|Point){
  if(typeof node==='string')return nodes[node];
  if(typeof node!=='number')return node;
  const {x,y}=layout.plots.find(p=>p.number===node)!;
  return [x,y];
}

function footprint(plot:number,occupants:string[]){
  const dims=base(occupants[plot]);
  return dims?[dims.half*2,dims.depth*2]:
    plot===0?layout.generatorFootprint:layout.footprint;
}

// Route ends at the foundation edge facing the approach, not the anchor centre.
function approach(plot:number,occupants:string[],from:Point){
  const {x,y}=layout.plots.find(p=>p.number===plot)!;
  const [w,h]=footprint(plot,occupants);
  const half=w/2,depth=h/2;
  let dx=from[0]-x,dy=from[1]-y;
  if(Math.abs(dx)<1 && Math.abs(dy)<1){dx=0;dy=1}
  const metric=Math.abs(dx)/half+Math.abs(dy)/depth;
  const t=.9/metric;
  return [x+dx*t,y+dy*t];
}

function resolve(route:(string|number|Point)[],occupants:string[]){
  const pts=route.map(point);
  const out:Point[]=[];
  for(let i=0;i<route.length;i++){
    const node=route[i];
    if(typeof node==='number'){
      const prev=pts[i-1]??[layout.origin[0],layout.origin[1]];
      out.push(i===route.length-1?approach(node,occupants,prev):pts[i]);
    }else out.push(pts[i]);
  }
  return out;
}

// Sample in ground-plane distances so northbound tracks foreshorten with the scene.
function sample(route:Point[]){
  const points:Point[]=[];
  for(let i=0;i<route.length-1;i++){
    const [a,b,c,d]=[route[i-1]??route[i],route[i],route[i+1],route[i+2]??route[i+1]];
    const count=Math.ceil(Math.hypot(c[0]-b[0],(c[1]-b[1])/ratio)/2);
    for(let j=0;j<count;j++){
      const t=j/count;
      points.push(b.map((v,k)=>v+.5*t*(c[k]-a[k]+t*(2*a[k]-5*v+4*c[k]-d[k]+
        t*(3*(v-c[k])+d[k]-a[k])))));
    }
  }
  return points;
}

function base(id:string){
  if(!Object.hasOwn(sprites,id))return;
  const spec=sprites[id as keyof typeof sprites];
  return {
    half:Math.min(spec.footprint[0],spec.render[0])/2,
    depth:Math.min(spec.footprint[1]/2,(1-spec.pivot[1])*spec.render[1])
  };
}

function network(ctx:Context,occupants:string[]){
  const random=noise(91);
  const occ=occupants;
  ctx.save();
  ctx.scale(1,ratio);
  ctx.lineCap=ctx.lineJoin='round';
  const roads=paths.routes.map((route,i)=>{
    const points=sample(resolve(route,occ));
    const loop=i<2;
    const radius=loop?14:12;
    return points.slice(1).map(([x,y],j)=>{
      const dx=x-points[j][0],dy=(y-points[j][1])/ratio;
      const len=Math.hypot(dx,dy)||1;
      return {x,y:y/ratio,nx:-dy/len,ny:dx/len,r:radius+1.6*Math.sin(j/11+i)+random()*2};
    });
  });
  // Wider packed loop, narrower approaches.
  for(const [size,color] of [[43,'#dae9fa32'],[37,'#32415628'],[31,'#454e5a42'],[24,'#616a7340'],[16,'#a4abb43c']] as const){
    ctx.strokeStyle=color;
    for(const [index,road] of roads.entries()){
      const loop=index<2;
      ctx.beginPath();
      road.forEach(({x,y,nx,ny,r},i)=>{
        const offset=(r-size*.39)*.26+(random()-.5)*(loop?1.2:1.6);
        if(!i)ctx.moveTo(x,y);
        else ctx.lineTo(x+nx*offset,y+ny*offset);
      });
      ctx.lineWidth=size*(loop?0.58:0.82);
      if(loop && size>30)ctx.setLineDash([28,22]);
      else ctx.setLineDash([]);
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }
  for(const road of roads){
    for(const {x,y,nx,ny,r} of road){
      for(let i=0;i<18;i++){
        const side=random()<.5?-1:1;
        const edge=i<5;
        const offset=side*(edge?r+random()*7:random()*r);
        const size=edge?random()*5+1:random()*2.2+.4;
        ctx.fillStyle=edge?(random()<.65?'#e4f2ff58':'#78889a50'):
          random()<.62?'#23293242':'#e0e5e94c';
        ctx.fillRect(x+nx*offset-size/2+random()*2,y+ny*offset-size/2,size,size*.8);
      }
    }
    for(const side of [-1,1]){
      ctx.beginPath();
      road.forEach(({x,y,nx,ny},i)=>{
        const offset=side*6.2+1.1*Math.sin(i/15)+random()*.6;
        ctx.lineTo(x+nx*offset,y+ny*offset);
      });
      ctx.strokeStyle='#29344169';
      ctx.lineWidth=2.7;
      ctx.stroke();
      ctx.strokeStyle='#d2dae351';
      ctx.setLineDash([.8,3.2]);
      ctx.lineWidth=2;
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }
  ctx.restore();
  // Reserve every footprint, including future construction and locked plots.
  ctx.globalCompositeOperation='destination-out';
  ctx.fillStyle='black';
  for(const {x,y,number} of layout.plots){
    const [w,h]=footprint(number,occ);
    ctx.beginPath();
    ctx.moveTo(x-w/2-1,y);
    ctx.lineTo(x,y-h/2-1);
    ctx.lineTo(x+w/2+1,y);
    ctx.lineTo(x,y+h/2+1);
    ctx.closePath();
    ctx.fill();
  }
}

function foundation(ctx:Context,id:string,n:number,shadow:boolean){
  const dims=base(id);
  if(!dims)return;
  const {half,depth}=dims;
  const {x,y}=layout.plots.find(p=>p.number===n)!;
  const random=noise(812+n*319);
  // Soft overlapping deposits follow the base only. Light falls from upper left.
  const passes=shadow?86:92;
  for(let i=0;i<passes;i++){
    const t=i/passes*Math.PI*2;
    const dx=Math.cos(t),dy=Math.sin(t);
    const reach=1/(Math.abs(dx)+Math.abs(dy))**.62;
    const scale=shadow ? .96 : 1.06+random()*.13;
    const u=x+dx*half*reach*scale+(shadow?3.5:0);
    const v=y+dy*depth*reach*scale+(shadow?3.5:0);
    const r=(shadow?13:12)+random()*15;
    ctx.save();
    ctx.translate(u,v);
    ctx.scale(1,ratio);
    const fade=ctx.createRadialGradient(0,0,0,0,0,r);
    fade.addColorStop(0,shadow?'#142f4f4d':random()<.55?'#e8f4ffb8':'#647a945f');
    fade.addColorStop(.65,shadow?'#0f254020':'#b8d0ea35');
    fade.addColorStop(1,shadow?'#0c203800':'#b4cbe000');
    ctx.fillStyle=fade;
    ctx.fillRect(-r,-r,r*2,r*2);
    ctx.restore();
    if(!shadow){
      ctx.fillStyle='#e8f4ff88';
      for(let j=0;j<9;j++)ctx.fillRect(u+random()*26-13,v+random()*14-7,random()*4.5,random()*2.2);
    }
  }
}

export function GroundLayer({layer,occupants=''}:{layer:Layer;occupants?:string}){
  const ref=useRef<HTMLCanvasElement>(null);
  useEffect(()=>{
    const canvas=ref.current!;
    const ctx=canvas.getContext('2d');
    if(!ctx)return;
    ctx.save();
    ctx.clearRect(0,0,width,height);
    if(layer==='network')network(ctx,occupants.split(','));
    else occupants.split(',').forEach((id,n)=>{if(id)foundation(ctx,id,n,layer==='contact')});
    ctx.restore();
  },[layer,occupants]);
  return <canvas aria-hidden="true" ref={ref} data-layer={layer} width={width} height={height}/>;
}
