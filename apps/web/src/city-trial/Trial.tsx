import {useEffect, useRef, useState} from 'react';
import {useTranslation} from 'react-i18next';
import type {City} from '../api/client';
import {PanelFrame} from '../design-system';
import {footprint,GroundLayer} from './GroundLayers';
import layout from './anchors.json';
import expansion from './expansion.json';
import sprites from './sprites.json';
import './geometry.css';
import './trial.css';

const additions:Record<number,string>=expansion;
const variable=Object.keys(sprites).filter(id=>id!=='generator' && id!=='command_center');
const batch=variable.filter(id=>Number(sprites[id as keyof typeof sprites].reference.slice(1))>=21);
const images=import.meta.glob<string>(['./sprites/*--{256,512}w.webp','!./sprites/generator--city--{256,512}w.webp','./sprites/generator--city--{320,640}w.webp'],{eager:true,query:'?url',import:'default'});
const terrain=import.meta.glob<string>('./terrain/*.webp',{eager:true,query:'?url',import:'default'});
const [cx,cy]=layout.origin;
const [width,height]=layout.viewport;
const ratio=layout.compression;

function Sprite({id,detail=false}:{id:string;detail?:boolean}){
  const [failed,fail]=useState(false);
  const src=(file:{name:string})=>images['./sprites/'+file.name];
  const spec=sprites[id as keyof typeof sprites];
  if(!spec || failed || !src(spec.files[0])) return null;
  return <img alt="" draggable={false} data-building={id} onError={()=>fail(true)}
    src={src(spec.files[0])} srcSet={spec.files.map(file=>src(file)+' '+file.width+'w').join(',')}
    sizes={detail?'240px':Math.ceil(spec.render[0]*64/62)+'px'}/>;
}

function diamond(number:number,id?:string,scale=1){
  const [w,h]=footprint(number,id).map(size=>size*scale);
  return 'M0 '+(-h/2)+' L'+w/2+' 0 0 '+h/2+' '+(-w/2)+' 0 Z';
}

function Ground({roads,rings,view,plots}:{roads:boolean;rings:boolean;view:string;plots:{number:number;building?:string|null;locked:boolean}[]}){
  const registration=view==='registration';
  return <svg className="trial-ground" aria-hidden="true" viewBox={'0 0 '+width+' '+height}>
    {roads && <g className="trial-roads" transform={'translate('+cx+' '+cy+') scale(1 '+ratio+')'}>
      {layout.ringRadii.map(r=><circle key={r} r={r} stroke="#253b4b" strokeOpacity=".6" strokeWidth="19" fill="none"/>)}
      {Array.from({length:8},(_,i)=><line key={i} x1={80} x2={layout.ringRadii.at(-1)} transform={'rotate('+i*45+')'}
        stroke="#374e60" strokeOpacity=".42" strokeWidth={12}/>)}
    </g>}
    {rings && <g className="trial-rings" fill="none" stroke="#094a62" strokeWidth="2.5" strokeDasharray="9 6">
      {layout.ringRadii.map(r=><ellipse key={r} cx={cx} cy={cy} rx={r} ry={r*ratio}/>)}
    </g>}
    {layout.plots.map(p=>{
      const state=plots.find(plot=>plot.number===p.number)!;
      if(!registration && !state.building && view==='buildings')return null;
      return <g key={p.number} transform={'translate('+p.x+' '+p.y+')'}>
        <path className="trial-foundation" d={diamond(p.number)}
          stroke={registration?'#9b2518':state.building?'none':'#203749'} strokeWidth="2.5"
          strokeDasharray={!registration && state.locked?'6 5':undefined}
          fill={registration?'none':'#223853'} fillOpacity={state.building ? .12 : .2}/>
        {registration && <>
          <path d="M-9 0H9 M0 -9V9" stroke="#9b2518" strokeWidth="3"/>
          <text y="-14" fontSize="18" fontWeight="bold" textAnchor="middle" fill="#141e25"
            stroke="white" strokeWidth="4" paintOrder="stroke">{p.number}</text>
        </>}
      </g>;
    })}
  </svg>;
}

export default function Trial({city,close}:{city:City;close:()=>void}){
  const {t,i18n}=useTranslation();
  const text=(en:string,pl:string)=>i18n.language==='pl'?pl:en;
  const [study,setStudy]=useState(true);
  const [arrangement,setArrangement]=useState('full');
  const [view,setView]=useState('interactive');
  const [rings,setRings]=useState(false);
  const [ground,setGround]=useState(7);
  const [roads,setRoads]=useState(false);
  const [fallback,setFallback]=useState(false);
  const [failed,setFailed]=useState(false);
  const [legacy,setLegacy]=useState(false);
  const prefix=legacy?'terrain':'terrain-v2';
  const base=terrain['./terrain/'+prefix+'--1x.webp'];
  const native=terrain['./terrain/'+prefix+'--2x.webp'];
  const illustrated=base && !fallback && !failed;
  const interactive=view==='interactive';
  const buildings=interactive || view==='buildings';
  const [selected,select]=useState(0);
  const viewport=useRef<HTMLDivElement>(null);
  const heading=useRef<HTMLHeadingElement>(null);
  useEffect(()=>{ heading.current?.focus({preventScroll:true}); },[]);
  function center(number:number){
    const el=viewport.current;
    const point=layout.plots.find(a=>a.number===number);
    if(!el || !point) return;
    el.scrollLeft=el.scrollWidth*point.x/width-el.clientWidth/2;
    el.scrollTop=el.scrollHeight*point.y/height-el.clientHeight/2;
  }
  useEffect(()=>{ center(0); },[]);
  const plots=layout.plots.map(anchor=>{
    const real=city.plots.find(plot=>plot.number===anchor.number);
    const base=anchor.study??additions[anchor.number];
    const sample=arrangement==='original'?anchor.study:
      arrangement==='full'||anchor.number<2?base:
      arrangement==='batch1'?batch[anchor.number-2]:
      arrangement==='batch2'?batch[(anchor.number+8)%12]:arrangement;
    return {number:anchor.number,ring:anchor.ring,
      building:study?sample:real?.building,locked:study?arrangement==='original' && !!anchor.studyLocked:!real?.unlocked};
  });
  const title=(id:string|null|undefined)=>id?t('buildings.'+id):t('emptyPlot');
  const occupants=plots.map(p=>p.building??'').join(',');
  const current=plots.find(p=>p.number===selected)!;
  const art=current.building && Object.hasOwn(sprites,current.building) ? current.building : null;
  const compatible=city.plots.length===plots.length && plots.every(p=>city.plots.some(x=>x.number===p.number && x.ring===p.ring));
  const status=(p:typeof current)=>p.locked?t('lockedPlot'):title(p.building);
  return <section className="trial">
    <div className="trial-bar">
      <h1 tabIndex={-1} ref={heading}>UI-03E · {city.name}</h1>
      <button aria-pressed={study} onClick={()=>setStudy(true)}>{text('Art study','Studium grafiki')}</button>
      <button aria-pressed={!study} disabled={!compatible} onClick={()=>setStudy(false)}>{text('Live plots','Działki miasta')}</button>
      <button onClick={close}>{text('Back to city','Wróć do miasta')}</button>
    </div>
    <div className="terrain-controls">
      <select aria-label={text('Terrain','Teren')} name="plate" value={prefix}
        onChange={event=>{setLegacy(event.target.value==='terrain');setFallback(false);setFailed(false);}}>
        <option value="terrain-v2">{text('Terrain','Teren')} v2</option>
        <option value="terrain">{text('Terrain','Teren')} v1</option>
      </select>
      <select aria-label={text('View','Widok')} value={view} onChange={event=>setView(event.target.value)}>
        <option value="interactive">{text('Inspect plots','Wybór działek')}</option>
        <option value="clean">{text('Terrain only','Sam teren')}</option>
        <option value="registration">{text('Registration · IDs 0–11','Obrysy · ID 0–11')}</option>
        <option value="buildings">{text('Buildings','Budynki')}</option>
      </select>
      {study && <select name="study" aria-label={text('Art study','Studium grafiki')} value={arrangement}
        onChange={event=>setArrangement(event.target.value)}>
        <option value="full">{text('Original 12','Pierwsze 12')}</option>
        <option value="original">{text('9 buildings and locks','9 budynków i blokady')}</option>
        <option value="batch1">{text('New buildings I','Nowe budynki I')}</option>
        <option value="batch2">{text('New buildings II','Nowe budynki II')}</option>
        {variable.map(id=><option key={id} value={id}>{title(id)} × 10</option>)}
      </select>}
      <label><input type="checkbox" name="rings" checked={rings && view!=='clean'} disabled={view==='clean'}
        onChange={e=>setRings(e.target.checked)}/>{t('heatRings')}</label>
      <label><input type="checkbox" name="roads" checked={roads && view!=='clean'} disabled={view==='clean'}
        onChange={e=>setRoads(e.target.checked)}/>{text('Road guides','Osie dróg')}</label>
      <label><input type="checkbox" name="fallback" checked={!illustrated} disabled={!base || failed}
        onChange={e=>setFallback(e.target.checked)}/>{text('Procedural','Proceduralny')}</label>
    </div>
    <div className="terrain-controls surface-options">
      <button type="button" name="baseline" disabled={!buildings} aria-pressed={ground===8} onClick={()=>setGround(8)}>UI-03D · {text('Before','Przed')}</button>
      <button type="button" name="combined" disabled={!buildings} aria-pressed={ground===7} onClick={()=>setGround(7)}>{text('All layers','Wszystkie warstwy')}</button>
      {(['network','blend','contact'] as const).map((name,i)=>
        <label key={name}><input type="checkbox" name={name} disabled={!buildings} checked={buildings && !!(ground & (1<<i))}
          onChange={()=>setGround(value=>(value&7)^(1<<i))}/>
          {[text('Snow roads','Drogi śnieżne'),text('Foundation snow','Śnieg przy fundamentach'),text('Contact shadows','Cienie pod budynkami')][i]}
        </label>)}
    </div>
    <p className="trial-note">{illustrated?text('Terrain validation','Weryfikacja terenu'):text('Temporary procedural terrain','Tymczasowy teren proceduralny')} · {study?
      text('Sample placements and locks only','Przykładowe rozmieszczenie i blokady'):text('Read-only city data','Dane miasta tylko do odczytu')}</p>
    {interactive && <select className="trial-jump" aria-label={t('cityPlots')} value={selected}
      onChange={event=>{const n=Number(event.target.value);select(n);center(n);}}>
      {plots.map(p=><option key={p.number} value={p.number}>{p.number+1} · {status(p)}</option>)}
    </select>}
    <div className="trial-grid">
      <div className="trial-viewport" ref={viewport}>
        <div className="trial-board" data-view={view} data-integrated={buildings && ground!==8}>
          {illustrated && <img key={prefix} className="trial-terrain" alt="" draggable={false} src={base}
            srcSet={native?base+' 1x, '+native+' 2x':undefined} onError={()=>setFailed(true)}/>}
          {buildings && !!(ground&1) && <GroundLayer layer="network" occupants={occupants}/>}
          {buildings && !!(ground&2) && <GroundLayer layer="blend" occupants={occupants} roads={!!(ground&1)}/>}
          {buildings && !!(ground&4) && <GroundLayer layer="contact" occupants={occupants}/>}
          {view!=='clean' && <Ground plots={plots} roads={roads} rings={rings} view={view}/>}
          {buildings && plots.map(p=>{
            const available=p.building && Object.hasOwn(sprites,p.building);
            if(!interactive && !available)return null;
            return <button type="button" className="trial-lot" data-occupied={!!available} data-plot={p.number} key={p.number}
              aria-pressed={interactive && p.number===selected} data-locked={p.locked}
              aria-label={t('plotLabel',{number:p.number+1,building:title(p.building)})+' · '+t('ring',{number:p.ring})+(p.locked?' · '+t('lockedPlot'):'')}
              onClick={()=>{select(p.number);setView('interactive')}}>
              {available && p.building?<Sprite key={p.building} id={p.building}/>:
                <span className="trial-empty">{status(p)}</span>}
              {interactive && <span className="trial-pin">{String(p.number+1).padStart(2,'0')}</span>}
            </button>;
          })}
          {interactive && <svg className="trial-selection" aria-hidden="true" viewBox={'0 0 '+width+' '+height}>
            {layout.plots.filter(p=>p.number===selected).map(p=>{
              const d=diamond(p.number,art??undefined,1.1);
              return <g key={p.number} transform={'translate('+p.x+' '+p.y+')'}>
                <path className="trial-selection-pad" d={d}/>
                <path className="trial-selection-rim" d={d}/>
                <path className="trial-selection-corners" d={d} pathLength="100" strokeDasharray="7 18" strokeDashoffset="3.5"/>
              </g>;
            })}
          </svg>}
        </div>
      </div>
      {interactive && <aside aria-live="polite">
        <PanelFrame>
          <div className="eyebrow">{String(selected+1).padStart(2,'0')} · {t('ring',{number:current.ring})}</div>
          <h2>{title(current.building)}</h2>
          {art && <Sprite id={art} key={art} detail/>}
          {current.locked && <strong>{t('lockedPlot')}</strong>}
          {current.building && !art && <p>{text('Artwork pending','Brak grafiki')}</p>}
          <p>{t(current.locked?'unlockPlots':current.building?'buildingDescriptions.'+current.building:'emptyPlotDescription')}</p>
        </PanelFrame>
      </aside>}
    </div>
  </section>;
}
