import {useEffect, useRef, useState} from 'react';
import {useTranslation} from 'react-i18next';
import type {City, Identity} from '../api/client';
import type {useShellSeason} from '../game/Shell';
import {PanelFrame} from '../design-system';
import {ConstructionQueue} from '../game/city/ConstructionQueue';
import {PlotDetails} from '../game/city/PlotDetails';
import {ResourceLedger} from '../game/city/ResourceLedger';
import {CityChrome} from '../game/city/CityChrome';
import {constructionBlocked, jobProgressTrack, jobTimerLabel} from '../game/city/construction';
import {buildPlotAccessibleName} from '../game/city/plotAccessibility';
import {mergePlotBoard, type PlotBoardState} from '../game/city/plotBoardState';
import {Quests} from '../game/Quests';
import {Standings} from '../game/Standings';
import {makeAmountFormatter} from '../game/city/formatAmount';
import {useGameClock} from '../game/city/useGameClock';
import {duration} from '../game/common';
import {Survival} from '../game/Survival';
import type {GameCommand} from '../game/useCommand';
import {footprint, GroundLayer} from './GroundLayers';
import layout from './anchors.json';
import expansion from './expansion.json';
import sprites from './sprites.json';
import './geometry.css';
import './trial.css';

const additions: Record<number, string> = expansion;
const variable = Object.keys(sprites).filter(id => id !== 'generator' && id !== 'command_center');
const batch = variable.filter(id => Number(sprites[id as keyof typeof sprites].reference.slice(1)) >= 21);
const images = import.meta.glob<string>(['./sprites/*--{256,512}w.webp', '!./sprites/generator--city--{256,512}w.webp', './sprites/generator--city--{320,640}w.webp'], {eager: true, query: '?url', import: 'default'});
const terrain = import.meta.glob<string>('./terrain/*.webp', {eager: true, query: '?url', import: 'default'});
const [cx, cy] = layout.origin;
const [width, height] = layout.viewport;
const ratio = layout.compression;

export type TrialExtraPanel = 'none' | 'survival' | 'quests' | 'standings' | 'ledger';

function Sprite({id, detail = false, unfinished = false}: {id: string; detail?: boolean; unfinished?: boolean}) {
  const [failed, fail] = useState(false);
  const src = (file: {name: string}) => images['./sprites/' + file.name];
  const spec = sprites[id as keyof typeof sprites];
  if (!spec || failed || !src(spec.files[0])) return null;
  return <img alt="" draggable={false} data-building={id} className={unfinished ? 'trial-sprite-unfinished' : undefined}
    onError={() => fail(true)} src={src(spec.files[0])}
    srcSet={spec.files.map(file => src(file) + ' ' + file.width + 'w').join(',')}
    sizes={detail ? '240px' : Math.ceil(spec.render[0] * 64 / 62) + 'px'}/>;
}

function diamond(number: number, id?: string, scale = 1) {
  const [w, h] = footprint(number, id).map(size => size * scale);
  return 'M0 ' + (-h / 2) + ' L' + w / 2 + ' 0 0 ' + h / 2 + ' ' + (-w / 2) + ' 0 Z';
}

function Ground({roads, rings, view, plots}: {roads: boolean; rings: boolean; view: string;
  plots: {number: number; building?: string | null; locked: boolean}[]}) {
  const registration = view === 'registration';
  return <svg className="trial-ground" aria-hidden="true" viewBox={'0 0 ' + width + ' ' + height}>
    {roads && <g className="trial-roads" transform={'translate(' + cx + ' ' + cy + ') scale(1 ' + ratio + ')'}>
      {layout.ringRadii.map(r => <circle key={r} r={r} stroke="#253b4b" strokeOpacity=".6" strokeWidth="19" fill="none"/>)}
      {Array.from({length: 8}, (_, i) => <line key={i} x1={80} x2={layout.ringRadii.at(-1)} transform={'rotate(' + i * 45 + ')'}
        stroke="#374e60" strokeOpacity=".42" strokeWidth={12}/>)}
    </g>}
    {rings && <g className="trial-rings" fill="none" stroke="#094a62" strokeWidth="2.5" strokeDasharray="9 6">
      {layout.ringRadii.map(r => <ellipse key={r} cx={cx} cy={cy} rx={r} ry={r * ratio}/>)}
    </g>}
    {layout.plots.map(p => {
      const state = plots.find(plot => plot.number === p.number)!;
      if (!registration && !state.building && view === 'buildings') return null;
      return <g key={p.number} transform={'translate(' + p.x + ' ' + p.y + ')'}>
        <path className="trial-foundation" d={diamond(p.number)}
          stroke={registration ? '#9b2518' : state.building ? 'none' : '#203749'} strokeWidth="2.5"
          strokeDasharray={!registration && state.locked ? '6 5' : undefined}
          fill={registration ? 'none' : '#223853'} fillOpacity={state.building ? .12 : .2}/>
        {registration && <>
          <path d="M-9 0H9 M0 -9V9" stroke="#9b2518" strokeWidth="3"/>
          <text y="-14" fontSize="18" fontWeight="bold" textAnchor="middle" fill="#141e25"
            stroke="white" strokeWidth="4" paintOrder="stroke">{p.number}</text>
        </>}
      </g>;
    })}
  </svg>;
}

function MapBadge({state, gameUs, survival}: {state: PlotBoardState; gameUs: number; survival: boolean}) {
  const {t} = useTranslation();
  const level = state.building && (state.level > 0 || state.job)
    ? <span className="trial-badge trial-badge-level">{state.level}</span> : null;
  const temp = survival && state.temperatureCenti != null && state.building && state.level > 0
    ? <span className="trial-badge trial-badge-temp">{(state.temperatureCenti / 100).toFixed(0)}°</span> : null;
  if (state.mapLabel === 'locked' || state.mapLabel === 'empty') return temp;
  if (state.mapLabel === 'paused') {
    return <>{level}{temp}<span className="trial-badge trial-badge-pause trial-badge-status">{t('survivalUI.paused')}</span></>;
  }
  if (state.mapLabel === 'constructing' && state.job) {
    const label = jobTimerLabel(state.job, gameUs) || t('survivalUI.paused');
    const track = jobProgressTrack(state.job, gameUs);
    return <>{level}{temp}<span className="trial-badge trial-badge-work trial-badge-status">{label}</span>
      {track && <progress className="trial-lot-progress" aria-hidden="true" max={track.max} value={track.value}/>}</>;
  }
  if (state.mapLabel === 'damaged') {
    return <>{level}{temp}<span className="trial-badge trial-badge-damage trial-badge-status">{t('cityTrial.damage')}</span></>;
  }
  return <>{level}{temp}</>;
}

export default function Trial({city, close, onSwitchClassic, playerView = false, command, identity, season, stale, panel, onPanelChange}: {
  city: City; close?: () => void; onSwitchClassic?: () => void; playerView?: boolean;
  command: GameCommand; identity: Identity;
  season: ReturnType<typeof useShellSeason>; stale: boolean;
  panel: TrialExtraPanel; onPanelChange: (panel: TrialExtraPanel) => void;
}) {
  const {t, i18n} = useTranslation();
  const gameUs = useGameClock(city.clock);
  const format = makeAmountFormatter(city, i18n.language);
  const blocked = constructionBlocked(command.busy, stale, city.catching_up);
  const [study, setStudy] = useState(false);
  const [arrangement, setArrangement] = useState('full');
  const [view, setView] = useState('interactive');
  const [rings, setRings] = useState(city.survival != null);
  const [ground, setGround] = useState(7);
  const [roads, setRoads] = useState(false);
  const [fallback, setFallback] = useState(false);
  const [failed, setFailed] = useState(false);
  const [legacy, setLegacy] = useState(false);
  const [choice, setChoice] = useState('');
  const prefix = legacy ? 'terrain' : 'terrain-v2';
  const base = terrain['./terrain/' + prefix + '--1x.webp'];
  const native = terrain['./terrain/' + prefix + '--2x.webp'];
  const illustrated = base && !fallback && !failed;
  const interactive = view === 'interactive';
  const buildings = interactive || view === 'buildings';
  const [selected, select] = useState(0);
  const viewport = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus({preventScroll: true}); }, []);
  function center(number: number) {
    const el = viewport.current;
    const point = layout.plots.find(a => a.number === number);
    if (!el || !point) return;
    el.scrollLeft = el.scrollWidth * point.x / width - el.clientWidth / 2;
    el.scrollTop = el.scrollHeight * point.y / height - el.clientHeight / 2;
  }
  useEffect(() => { center(0); }, []);
  const boardStates: PlotBoardState[] = layout.plots.map(anchor => {
    if (!study) return mergePlotBoard(city, anchor.ring, anchor.number);
    const baseId = anchor.study ?? additions[anchor.number];
    const sample = arrangement === 'original' ? anchor.study :
      arrangement === 'full' || anchor.number < 2 ? baseId :
        arrangement === 'batch1' ? batch[anchor.number - 2] :
          arrangement === 'batch2' ? batch[(anchor.number + 8) % 12] : arrangement;
    const building = (typeof sample === 'string' ? sample : null) ?? null;
    const unlocked = !(arrangement === 'original' && !!anchor.studyLocked);
    return {number: anchor.number, ring: anchor.ring, building, unlocked, level: building ? 1 : 0,
      condition: null, temperatureCenti: null, job: undefined, showFinishedArt: Boolean(building),
      mapLabel: !unlocked ? 'locked' : building ? 'level' : 'empty'};
  });
  const groundPlots = boardStates.map(p => ({number: p.number, building: p.building, locked: !p.unlocked}));
  const title = (id: string | null | undefined) => id ? t('buildings.' + id) : t('emptyPlot');
  const occupants = boardStates.map(p => p.building ?? '').join(',');
  const current = boardStates.find(p => p.number === selected)!;
  const art = current.building && Object.hasOwn(sprites, current.building) ? current.building : null;
  const status = (p: typeof current) => !p.unlocked ? t('lockedPlot') : title(p.building);
  const navigatePlot = (plot: number) => {
    select(plot);
    setView('interactive');
    center(plot);
    setChoice('');
  };
  const setPanel = (next: TrialExtraPanel) => onPanelChange(next);
  return <section className="trial trial-playable">
    <div className="trial-bar">
      <h1 tabIndex={-1} ref={heading}>{playerView ? t('cityView.heading', {name: city.name})
        : `${t('cityTrial.title')} · ${city.name}`}</h1>
      {(playerView ? onSwitchClassic : close) && <button type="button" onClick={playerView ? onSwitchClassic : close}>
        {playerView ? t('cityView.switchClassic') : t('cityTrial.backToClassic')}
      </button>}
    </div>
    {!study && <div className="trial-above-board">
      <CityChrome city={city} identity={identity} command={command} season={season} gameUs={gameUs} format={format} variant="trial-toolbar"/>
      <TrialPanelTabs panel={panel} setPanel={setPanel} city={city} season={season}/>
    </div>}
    {interactive && <select className="trial-jump" aria-label={t('cityPlots')} value={selected}
      onChange={event => navigatePlot(Number(event.target.value))}>
      {boardStates.map(p => <option key={p.number} value={p.number}>{p.number + 1} · {status(p)}</option>)}
    </select>}
    <div className={'trial-grid' + (interactive && !study ? ' trial-grid-play' : '')}>
      <div className="trial-viewport" ref={viewport}>
        <div className="trial-board" data-view={view} data-integrated={buildings && ground !== 8}>
          {illustrated && <img key={prefix} className="trial-terrain" alt="" draggable={false} src={base}
            srcSet={native ? base + ' 1x, ' + native + ' 2x' : undefined} onError={() => setFailed(true)}/>}
          {buildings && !!(ground & 1) && <GroundLayer layer="network" occupants={occupants}/>}
          {buildings && !!(ground & 2) && <GroundLayer layer="blend" occupants={occupants} roads={!!(ground & 1)}/>}
          {buildings && !!(ground & 4) && <GroundLayer layer="contact" occupants={occupants}/>}
          {view !== 'clean' && <Ground plots={groundPlots} roads={roads} rings={rings} view={view}/>}
          {buildings && boardStates.map(p => {
            const spriteId = p.building && Object.hasOwn(sprites, p.building) ? p.building : null;
            const showSprite = spriteId && (study ? Boolean(p.building) : (p.showFinishedArt || Boolean(p.job)));
            const unfinished = Boolean(spriteId && p.level === 0);
            if (!interactive && !showSprite) return null;
            return <button type="button" className="trial-lot" data-occupied={!!showSprite} data-plot={p.number} key={p.number}
              data-level={p.level} data-paused={p.job?.paused_reason ? 'true' : undefined}
              data-damaged={p.mapLabel === 'damaged' ? 'true' : undefined}
              data-under-work={p.job ? 'true' : undefined}
              aria-pressed={interactive && p.number === selected} data-locked={!p.unlocked}
              aria-label={buildPlotAccessibleName(t, p, gameUs, city, title(p.building))}
              onClick={() => navigatePlot(p.number)}>
              {showSprite && spriteId ? <Sprite key={spriteId} id={spriteId} unfinished={unfinished}/> :
                <span className="trial-empty">{status(p)}</span>}
              {interactive && <>
                <span className="trial-pin" aria-hidden="true">{String(p.number + 1).padStart(2, '0')}</span>
                <MapBadge state={p} gameUs={gameUs} survival={Boolean(city.survival)}/>
              </>}
            </button>;
          })}
          {interactive && <svg className="trial-selection" aria-hidden="true" viewBox={'0 0 ' + width + ' ' + height}>
            {layout.plots.filter(p => p.number === selected).map(p => {
              const d = diamond(p.number, art ?? undefined, 1.1);
              return <g key={p.number} transform={'translate(' + p.x + ' ' + p.y + ')'}>
                <path className="trial-selection-pad" d={d}/>
                <path className="trial-selection-rim" d={d}/>
                <path className="trial-selection-corners" d={d} pathLength="100" strokeDasharray="7 18" strokeDashoffset="3.5"/>
              </g>;
            })}
          </svg>}
        </div>
      </div>
      {interactive && !study && <>
        <aside className="trial-plot-panel" aria-live="polite" aria-labelledby="plot-heading">
          <PanelFrame>
            <PlotDetails city={city} plotNumber={selected} choice={choice} onChoice={setChoice} command={command}
              blocked={blocked} gameUs={gameUs} format={format} panelSurface="trial"/>
          </PanelFrame>
        </aside>
        <ConstructionQueue city={city} command={command} blocked={blocked} gameUs={gameUs} onGoToPlot={navigatePlot}/>
      </>}
      {interactive && study && <aside aria-live="polite">
        <PanelFrame>
          <div className="eyebrow">{String(selected + 1).padStart(2, '0')} · {t('ring', {number: current.ring})}</div>
          <h2>{title(current.building)}</h2>
          {art && <Sprite id={art} key={art} detail/>}
          {!current.unlocked && <strong>{t('lockedPlot')}</strong>}
          {current.building && !art && <p>{t('cityTrial.artPending')}</p>}
          <p>{t(!current.unlocked ? 'unlockPlots' : current.building ? 'buildingDescriptions.' + current.building : 'emptyPlotDescription')}</p>
        </PanelFrame>
      </aside>}
    </div>
    {!study && <TrialPanelBody panel={panel} city={city} identity={identity} command={command} season={season} blocked={blocked}/>}
    <details className="trial-diagnostics">
      <summary>{t('cityTrial.diagnostics')}</summary>
      <div className="terrain-controls" role="radiogroup" aria-label={t('cityTrial.dataSource')}>
        <button role="radio" aria-checked={study ? 'true' : 'false'} type="button" onClick={() => setStudy(true)}>{t('cityTrial.artStudy')}</button>
        <button role="radio" aria-checked={study ? 'false' : 'true'} type="button" onClick={() => setStudy(false)}>{t('cityTrial.livePlots')}</button>
        <select aria-label={t('cityTrial.terrain')} name="plate" value={prefix}
          onChange={event => {setLegacy(event.target.value === 'terrain'); setFallback(false); setFailed(false);}}>
          <option value="terrain-v2">{t('cityTrial.terrain')} v2</option>
          <option value="terrain">{t('cityTrial.terrain')} v1</option>
        </select>
        <select aria-label={t('cityTrial.view')} value={view} onChange={event => setView(event.target.value)}>
          <option value="interactive">{t('cityTrial.inspectPlots')}</option>
          <option value="clean">{t('cityTrial.terrainOnly')}</option>
          <option value="registration">{t('cityTrial.registration')}</option>
          <option value="buildings">{t('cityTrial.buildingsOnly')}</option>
        </select>
        {study && <select name="study" aria-label={t('cityTrial.artStudy')} value={arrangement}
          onChange={event => setArrangement(event.target.value)}>
          <option value="full">{t('cityTrial.originalTwelve')}</option>
          <option value="original">{t('cityTrial.nineAndLocks')}</option>
          <option value="batch1">{t('cityTrial.newBatchOne')}</option>
          <option value="batch2">{t('cityTrial.newBatchTwo')}</option>
          {variable.map(id => <option key={id} value={id}>{title(id)} × 10</option>)}
        </select>}
        <label><input type="checkbox" name="rings" checked={rings && view !== 'clean'} disabled={view === 'clean'}
          onChange={e => setRings(e.target.checked)}/>{t('heatRings')}</label>
        <label><input type="checkbox" name="roads" checked={roads && view !== 'clean'} disabled={view === 'clean'}
          onChange={e => setRoads(e.target.checked)}/>{t('cityTrial.roadGuides')}</label>
        <label><input type="checkbox" name="fallback" checked={!illustrated} disabled={!base || failed}
          onChange={e => setFallback(e.target.checked)}/>{t('cityTrial.procedural')}</label>
      </div>
      <div className="terrain-controls surface-options">
        <button type="button" name="baseline" disabled={!buildings} aria-pressed={ground === 8} onClick={() => setGround(8)}>UI-03D · {t('cityTrial.before')}</button>
        <button type="button" name="combined" disabled={!buildings} aria-pressed={ground === 7} onClick={() => setGround(7)}>{t('cityTrial.allLayers')}</button>
        {(['network', 'blend', 'contact'] as const).map((name, i) =>
          <label key={name}><input type="checkbox" name={name} disabled={!buildings} checked={buildings && !!(ground & (1 << i))}
            onChange={() => setGround(value => (value & 7) ^ (1 << i))}/>
            {[t('cityTrial.snowRoads'), t('cityTrial.foundationSnow'), t('cityTrial.contactShadows')][i]}
          </label>)}
      </div>
    </details>
    {!study && <CityChrome city={city} identity={identity} command={command} season={season} gameUs={gameUs} format={format} variant="trial-fold"/>}
  </section>;
}

function TrialPanelTabs({panel, setPanel, city, season}: {
  panel: TrialExtraPanel; setPanel: (p: TrialExtraPanel) => void; city: City;
  season: ReturnType<typeof useShellSeason>;
}) {
  const {t} = useTranslation();
  const items: {id: TrialExtraPanel; label: string; disabled?: boolean}[] = [
    {id: 'survival', label: t('cityTrial.heatingSurvival'), disabled: !city.survival},
    {id: 'quests', label: t('quests.title'), disabled: !season.data || season.isError},
    {id: 'standings', label: t('cityTrial.standings'), disabled: !season.data || season.isError},
    {id: 'ledger', label: t('resourceLedger')},
  ];
  return <div className="trial-panel-tabs" role="tablist" aria-label={t('cityTrial.cityPanels')}>
    {items.map(item => <button key={item.id} type="button" role="tab" aria-selected={panel === item.id}
      disabled={item.disabled} className={panel === item.id ? 'active' : undefined}
      onClick={() => setPanel(panel === item.id ? 'none' : item.id)}>{item.label}</button>)}
  </div>;
}

function TrialPanelBody({panel, city, identity, command, season, blocked}: {
  panel: TrialExtraPanel; city: City; identity: Identity; command: GameCommand;
  season: ReturnType<typeof useShellSeason>; blocked: boolean;
}) {
  const {i18n} = useTranslation();
  const format = makeAmountFormatter(city, i18n.language);
  if (panel === 'none') return null;
  return <div className="trial-panels trial-panels-body">
    {panel === 'survival' && city.survival && <Survival key={city.id} city={city} command={command} blocked={blocked}/>}
    {panel === 'quests' && season.data && !season.isError &&
      <Quests key={city.world.id} world={city.world.id} email={identity.email} command={command} active={season.data.phase !== null}/>}
    {panel === 'standings' && season.data && !season.isError &&
      <Standings world={city.world.id} email={identity.email} archived={season.data.archived}/>}
    {panel === 'ledger' && <ResourceLedger city={city} identity={identity} format={format}/>}
  </div>;
}