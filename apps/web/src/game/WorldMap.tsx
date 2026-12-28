import { mapKey, sameMap, selectedTile } from './world-map/mapTarget';
import { centered, clampViewport, extent, resizeView, tileKey } from './world-map/mapGeometry';
import { PanelFrame, PanelTabs, ResourceIcon, type ResourceKey } from '../design-system';
import './world-map/workspace.css';
import { useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import { ErrorNotice, gameDate } from './common';
import { MapCanvas } from './MapCanvas';
import { Missions, ScoutDispatch } from './Scout';
import { Raids } from './Raids';
import { BossRewards } from './BossRewards';
import { OutpostFounding, Outposts } from './Outposts';
import type { GameCommand } from './useCommand';
import { FriendlySupply } from './FriendlySupply';

export function WorldMap({ city, identity, command, stale, refreshing = false, onReport }: { city: City; identity: Identity; command: GameCommand; stale: boolean; refreshing?: boolean; onReport: (id: string) => void }) {
  const { t, i18n } = useTranslation();
  const [viewport, setViewport] = useState<{x: number | null; y: number | null; size: number}>({x:null,y:null,size:16});
  const [selected, setSelected] = useState('');
  const queryKey = mapKey(identity.email,city.world.id,viewport);
  const query = useQuery({queryKey,
    queryFn:()=>api.map(city.world.id,viewport.size,viewport.x,viewport.y),refetchInterval:15000,
    placeholderData:(previous, source)=>sameMap(source?.queryKey,queryKey) ? previous : undefined});
  const data = query.data;
  // Only an explicit Home resets the target. An off-screen target has no actionable tile.
  const key = selected || (data ? tileKey(data.origin) : '');
  const tile = data && selectedTile(data.tiles, key, query.isPlaceholderData);
  const intel = tile?.visibility === 'unknown' ? null : tile?.intel;
  const picker = useRef<HTMLSelectElement>(null);
  const view = data && extent(data.tiles);
  const locked = query.isFetching || query.isPlaceholderData;
  const actionStale = stale || query.isError || locked || !!data?.catching_up;
  function pan(dx: number, dy: number) {
    if (data && view && !locked) setViewport(clampViewport(data.size,view.size,view.x+dx,view.y+dy));
  }
  function zoom(size: number) {
    if (data && view && !locked) setViewport(resizeView(data.size,view,size));
  }
  function inspect(x: number, y: number) {
    if (!data) return;
    picker.current?.focus();
    setSelected(tileKey({x,y}));
    setViewport(centered(data.size,viewport.size,{x,y}));
  }
  const tabs = [
    {label:t('mapUI.missions'), content:<Missions city={city} identity={identity} onReport={onReport} command={command} stale={stale} refreshing={refreshing}/>},
    {label:t('mapUI.raids'), content:<Raids city={city} identity={identity} onReport={onReport} onInspect={inspect}/>},
    ...(city.outposts_available ? [{label:t('mapUI.outposts'), content:<Outposts city={city} identity={identity} command={command} stale={stale} onInspect={inspect}/>}] : []),
    ...(city.field_supply_rules?.friendly ? [{label:t('mapUI.logistics'), content:<FriendlySupply city={city} identity={identity} command={command} stale={stale} refreshing={refreshing}/>}] : []),
    {label:t('mapUI.rewards'), content:<BossRewards city={city} identity={identity} command={command}/>},
  ];
  return <section className="world-map">
    <div className="map-heading">
      <div><p className="eyebrow">{city.world.name} · {city.name}</p><h1>{t('mapUI.title')}</h1></div>
      <a href="#map-operations">{t('mapUI.operations')} ↓</a>
    </div>
    <ErrorNotice error={query.error} retry={()=>void query.refetch()}/>
    {data?.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {data && <div className="map-layout">
      <div className="map-board">
        <div className="map-controls">
          <button className="secondary" disabled={locked} onClick={()=>{setSelected('');setViewport(v=>({...v,x:null,y:null}));}}>{t('mapUI.home')}</button>
          <div role="group" aria-label={t('mapUI.zoom')}>
            <button disabled={locked || viewport.size>=32} aria-label={t('mapUI.zoomOut')} title={t('mapUI.zoomOut')} onClick={()=>zoom(viewport.size*2)}>−</button>
            <span>{view?.size} × {view?.size}</span>
            <button disabled={locked || viewport.size<=8} aria-label={t('mapUI.zoomIn')} title={t('mapUI.zoomIn')} onClick={()=>zoom(viewport.size/2)}>+</button>
          </div>
          <div role="group" aria-label={t('mapUI.pan')}>
            {([['west',-1,0,'←'],['north',0,-1,'↑'],['south',0,1,'↓'],['east',1,0,'→']] as const).map(([direction,dx,dy,arrow])=>
              <button key={direction} disabled={locked} title={t('mapUI.'+direction)} aria-label={t('mapUI.'+direction)}
                onClick={()=>pan(dx*viewport.size/2,dy*viewport.size/2)}>{arrow}</button>)}
          </div>
        </div>
        <MapCanvas key={JSON.stringify([identity.email, city.world.id])} data={data} selected={query.isPlaceholderData ? '' : key} onSelect={query.isPlaceholderData ? undefined : setSelected} onPan={pan} label={t('mapUI.canvasLabel')} fallback={t('mapUI.rendererFallback')}/>
        <details><summary>{t('mapUI.key')}</summary>
          <p>{t('mapUI.legend')}</p><p>{t('mapUI.intelligenceExplanation')}</p>
        </details>
      </div>
      <aside className="map-intelligence" aria-label={t('mapUI.selected')}>
        <PanelFrame>
          <label className="map-picker">{t('mapUI.selectTile')}
            <select ref={picker} disabled={query.isPlaceholderData} value={tile ? key : ''} onChange={event=>setSelected(event.target.value)}>
              {!tile && <option value="" disabled>{key}</option>}
              {data.tiles.map(item => {
                const known = item.visibility !== 'unknown' && item.intel;
                return <option key={tileKey(item)} value={tileKey(item)}>
                  {item.x}, {item.y} · {t('mapUI.'+item.visibility)}
                  {known && ' · '+t('terrainNames.'+known.terrain)}
                  {known && known.camp && ' · '+t('npcKinds.'+known.camp.kind)}
                </option>;
              })}
            </select>
          </label>
          <div className="map-readout" key={key} tabIndex={0}>
            {!tile ? <p role="status">{query.isPlaceholderData ? t('waiting') : t('mapUI.outside')}</p> : <>
            <div className="map-coordinate" aria-live="polite">
              <h2>{t('mapUI.coordinate',{x:tile.x,y:tile.y})}</h2>
              <span data-visibility={tile.visibility}>{t('mapUI.'+tile.visibility)}</span>
            </div>
            {intel ? <>
              <dl className="map-facts">
                <div><dt>{t('mapUI.terrain')}</dt><dd>{t('terrainNames.'+intel.terrain)}</dd></div>
                <div><dt>{t('mapUI.resource')}</dt><dd>{intel.resource
                  ? <><ResourceIcon name={intel.resource as ResourceKey}/>{t('resourcesNames.'+intel.resource)}</>
                  : t('mapUI.none')}</dd></div>
              </dl>
              {intel.city && <><h3>{intel.city.name}</h3><p>{t(`factions.${intel.city.faction}`)}</p></>}
              {intel.outpost && <><h3>{intel.outpost.name}</h3><p>{t(`outpostKinds.${intel.outpost.kind}`)} · {t('outpostUI.level', { level: intel.outpost.level })}</p>
                <p>{t('outpostUI.owner', { name: intel.outpost.owner.name })} · {t(`factions.${intel.outpost.owner.faction}`)}</p></>}
              {intel.camp && <section className="camp-intelligence"><h3>{t(`npcKinds.${intel.camp.kind}`)}</h3>
                <p>{t(`npcPhases.${intel.camp.phase}`)} · {t('npcUI.stage', { stage: intel.camp.stage })}</p>
                <p className="muted">{t('npcUI.lastKnown')}</p>
                {intel.camp.maximum_hp_milli != null && <><p>{t('bossUI.cooperation')}</p><p>{t('bossUI.health', { current: new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format((intel.camp.remaining_hp_milli || 0) / 1000), maximum: new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(intel.camp.maximum_hp_milli / 1000) })}</p></>}
                <ul>{Object.entries(intel.camp.units).map(([unit,count]) => <li key={unit}>{t(`units.${unit}`)} ×{count}</li>)}</ul>
                {intel.camp.next_change_us !== null && <p>{t('npcUI.nextChange', { time: gameDate(intel.camp.next_change_us, i18n.language) })}</p>}
              </section>}
              {tile.observed_us !== null && <p className="muted">{t('mapUI.observed',{time:gameDate(tile.observed_us,i18n.language)})}</p>}
            </> : <p>{t('mapUI.unknownExplanation')}</p>}
            <ScoutDispatch key={JSON.stringify([key,intel?.camp?.id,intel?.camp?.phase])} city={city} identity={identity} command={command} x={tile.x} y={tile.y}
              campId={intel?.camp?.id} campPhase={intel?.camp?.phase}
              atHome={tile.x === data.origin.x && tile.y === data.origin.y} stale={actionStale}/>
            {city.outposts_available && intel && !intel.city && !intel.camp && !intel.outpost && <OutpostFounding
              key={`${city.world.id}:${tile.x}:${tile.y}`} city={city} identity={identity} command={command} x={tile.x} y={tile.y}
              terrain={intel.terrain} resource={intel.resource} stale={actionStale}/>}
            </>}
          </div>
        </PanelFrame>
      </aside>
    </div>}
    <section id="map-operations" tabIndex={-1}>
      <h2>{t('mapUI.operations')}</h2>
      <PanelTabs label={t('mapUI.operations')} tabs={tabs}/>
    </section>
  </section>;
}
