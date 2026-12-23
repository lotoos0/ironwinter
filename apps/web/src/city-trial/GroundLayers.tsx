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
  ctx.save();
  ctx.scale(1,ratio);
  ctx.lineCap=ctx.lineJoin='round';
  const roads=paths.routes.map((route,i)=>{
    const points=sample(route.map(point));
    const radius=i<2?17:13;
    return points.slice(1).map(([x,y],j)=>{
      const dx=x-points[j][0],dy=(y-points[j][1])/ratio;
      const len=Math.hypot(dx,dy)||1;
      return {x,y:y/ratio,nx:-dy/len,ny:dx/len,r:radius+1.6*Math.sin(j/11+i)+random()*2};
    });
  });
  // Wider packed loop, narrower approaches.
  for(const [size,color] of [[43,'#dae9fa36'],[37,'#3241562d'],[31,'#454e5a47'],[24,'#616a7345'],[16,'#a4abb443']] as const){
    ctx.strokeStyle=color;
    for(const [index,road] of roads.entries()){
      ctx.beginPath();
      road.forEach(({x,y,nx,ny,r},i)=>{
        const offset=(r-size*.39)*.28+(random()-.5)*1.6;
        if(!i)ctx.moveTo(x,y);
        else ctx.lineTo(x+nx*offset,y+ny*offset);
      });
      ctx.lineWidth=size*(index<2?1:.76);
      ctx.stroke();
    }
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
    const dims=base(occupants[number]);
    const [w,h]=dims?[dims.half*2,dims.depth*2]:
      number===0?layout.generatorFootprint:layout.footprint;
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
  for(let i=0;i<78;i++){
    const t=i/78*Math.PI*2;
    const dx=Math.cos(t),dy=Math.sin(t);
    const reach=1/(Math.abs(dx)+Math.abs(dy))**.67;
    const scale=shadow ? .94 : 1.04+random()*.11;
    const u=x+dx*half*reach*scale+(shadow?4:0);
    const v=y+dy*depth*reach*scale+(shadow?4:0);
    const r=(shadow?12:11)+random()*13;
    ctx.save();
    ctx.translate(u,v);
    ctx.scale(1,ratio);
    const fade=ctx.createRadialGradient(0,0,0,0,0,r);
    fade.addColorStop(0,shadow?'#10294534':random()<.6?'#deedff95':'#5b71895a');
    fade.addColorStop(1,shadow?'#0c203800':'#b4cbe000');
    ctx.fillStyle=fade;
    ctx.fillRect(-r,-r,r*2,r*2);
    ctx.restore();
    if(!shadow){
      ctx.fillStyle='#e2f1ff72';
      for(let j=0;j<7;j++)ctx.fillRect(u+random()*24-12,v+random()*12-6,random()*4,random()*2);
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
