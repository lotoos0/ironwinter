import {useEffect, useRef, useState} from 'react';
import {useTranslation} from 'react-i18next';
import type {City} from '../api/client';
import {PanelFrame} from '../design-system';
import layout from './anchors.json';
import sprites from './sprites.json';
import './geometry.css';
import './trial.css';

const images=import.meta.glob<string>('./sprites/*.webp',{eager:true,query:'?url',import:'default'});
const [cx,cy]=layout.origin;
const [width,height]=layout.viewport;
const ratio=layout.compression;

function Sprite({id,detail=false}:{id:string;detail?:boolean}){
  const [failed,fail]=useState(false);
  const src=(w:number)=>images['./sprites/'+id+'--city--'+w+'w.webp'];
  if(failed || !src(256)) return null;
  return <img alt="" draggable={false} data-building={id} onError={()=>fail(true)}
    src={src(256)} srcSet={[256,512,1024].map(w=>src(w)+' '+w+'w').join(',')}
    sizes={detail?'240px':id==='generator'?'270px':'186px'}/>;
}

function Ground({selected}:{selected:number}){
  return <svg className="trial-ground" aria-hidden="true" viewBox={'0 0 '+width+' '+height}>
    <g transform={'translate('+cx+' '+cy+') scale(1 '+ratio+')'}>
      {layout.ringRadii.map(r=><g key={r}>
        <circle r={r} stroke="#253b4b" strokeOpacity=".6" strokeWidth="19" fill="none"/>
        <circle r={r} stroke="#d3e2e8" strokeWidth="2" strokeDasharray="9 6" fill="none"/>
      </g>)}
      {Array.from({length:8},(_,i)=><line key={i} x1={80} x2={556} transform={'rotate('+i*45+')'}
        stroke="#374e60" strokeOpacity=".42" strokeWidth={12}/>)}
    </g>
    {layout.plots.map(p=>{
      const [w,h]=p.number===0?layout.generatorFootprint:layout.footprint;
      const active=selected===p.number;
      return <path key={p.number} transform={'translate('+p.x+' '+p.y+')'}
        d={'M0 '+(-h/2)+' L'+w/2+' 0 0 '+h/2+' '+(-w/2)+' 0 Z'}
        stroke={active?'#ffcd72':'#cbdee9'} strokeWidth={active?6:2} strokeDasharray={active?undefined:'6 5'}
        fill={active?'#af7926':'#233b50'} fillOpacity=".42"/>;
    })}
  </svg>;
}

export default function Trial({city,close}:{city:City;close:()=>void}){
  const {t,i18n}=useTranslation();
  const text=(en:string,pl:string)=>i18n.language==='pl'?pl:en;
  const [study,setStudy]=useState(true);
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
    return {number:anchor.number,ring:anchor.ring,
      building:study?anchor.study:real?.building,locked:study?!!anchor.studyLocked:!real?.unlocked};
  });
  const title=(id:string|null|undefined)=>id?t('buildings.'+id):t('emptyPlot');
  const current=plots.find(p=>p.number===selected)!;
  const art=current.building && Object.hasOwn(sprites,current.building) ? current.building : null;
  const compatible=city.plots.length===plots.length && plots.every(p=>city.plots.some(x=>x.number===p.number && x.ring===p.ring));
  const status=(p:typeof current)=>p.locked?t('lockedPlot'):title(p.building);
  return <section className="trial">
    <div className="trial-bar">
      <h1 tabIndex={-1} ref={heading}>UI-03A · {city.name}</h1>
      <button aria-pressed={study} onClick={()=>setStudy(true)}>{text('Art study','Studium grafiki')}</button>
      <button aria-pressed={!study} disabled={!compatible} onClick={()=>setStudy(false)}>{text('Live plots','Działki miasta')}</button>
      <button onClick={close}>{text('Back to city','Wróć do miasta')}</button>
    </div>
    <p className="trial-note">{text('Temporary procedural terrain','Tymczasowy teren proceduralny')} · {study?
      text('Sample placements and locks only','Przykładowe rozmieszczenie i blokady'):text('Read-only city data','Dane miasta tylko do odczytu')}</p>
    <select className="trial-jump" aria-label={t('cityPlots')} value={selected}
      onChange={event=>{const n=Number(event.target.value);select(n);center(n);}}>
      {plots.map(p=><option key={p.number} value={p.number}>{p.number+1} · {status(p)}</option>)}
    </select>
    <div className="trial-grid">
      <div className="trial-viewport" ref={viewport}>
        <div className="trial-board">
          <Ground selected={selected}/>
          {plots.map(p=>{
            const available=p.building && Object.hasOwn(sprites,p.building);
            return <button type="button" className="trial-lot" data-plot={p.number} key={p.number}
              aria-pressed={p.number===selected} data-locked={p.locked}
              aria-label={t('plotLabel',{number:p.number+1,building:title(p.building)})+' · '+t('ring',{number:p.ring})+(p.locked?' · '+t('lockedPlot'):'')}
              onClick={()=>select(p.number)}>
              {available && p.building?<Sprite key={p.building} id={p.building}/>:
                <span className="trial-empty">{status(p)}</span>}
              <span className="trial-pin">{String(p.number+1).padStart(2,'0')}</span>
            </button>;
          })}
        </div>
      </div>
      <aside aria-live="polite">
        <PanelFrame>
          <div className="eyebrow">{String(selected+1).padStart(2,'0')} · {t('ring',{number:current.ring})}</div>
          <h2>{title(current.building)}</h2>
          {art && <Sprite id={art} key={art} detail/>}
          {current.locked && <strong>{t('lockedPlot')}</strong>}
          {current.building && !art && <p>{text('Artwork pending','Brak grafiki')}</p>}
          <p>{t(current.locked?'unlockPlots':current.building?'buildingDescriptions.'+current.building:'emptyPlotDescription')}</p>
        </PanelFrame>
      </aside>
    </div>
  </section>;
}
