import { mapKey, sameMap, selectedTile } from './world-map/mapTarget';
import { centered, clampViewport, extent, resizeView, tileKey } from './world-map/mapGeometry';
import { useState } from 'react';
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
    setSelected(tileKey({x,y}));
    setViewport(centered(data.size,viewport.size,{x,y}));
  }
  return <section><p className="eyebrow">{city.world.name} · {city.name}</p><h1>{t('mapUI.title')}</h1>
    <p>{t('mapUI.intelligenceExplanation')}</p><ErrorNotice error={query.error} retry={()=>void query.refetch()}/>
    <Raids city={city} identity={identity} onReport={onReport} onInspect={inspect}/>
    {data?.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {data && <><div className="map-controls"><button className="secondary" disabled={locked} onClick={()=>{setSelected('');setViewport(v=>({...v,x:null,y:null}));}}>{t('mapUI.home')}</button>
      <button className="secondary" disabled={locked || viewport.size<=8} onClick={()=>zoom(viewport.size/2)}>{t('mapUI.zoomIn')}</button>
      <button className="secondary" disabled={locked || viewport.size>=32} onClick={()=>zoom(viewport.size*2)}>{t('mapUI.zoomOut')}</button>
      {([['west',-1,0],['north',0,-1],['south',0,1],['east',1,0]] as const).map(([direction,dx,dy])=><button key={direction} className="secondary" disabled={locked} onClick={()=>pan(dx*viewport.size/2,dy*viewport.size/2)}>{t(`mapUI.${direction}`)}</button>)}</div>
      <div className="map-layout"><div><MapCanvas key={JSON.stringify([identity.email, city.world.id])} data={data} selected={query.isPlaceholderData ? '' : key} onSelect={query.isPlaceholderData ? undefined : setSelected} onPan={pan} label={t('mapUI.canvasLabel')} fallback={t('mapUI.rendererFallback')}/>
        <p className="muted">{t('mapUI.legend')}</p><label>{t('mapUI.selectTile')}<select disabled={query.isPlaceholderData} value={tile ? key : ''} onChange={event=>setSelected(event.target.value)}>
          {!tile && <option value="" disabled>{key}</option>}
          {data.tiles.map(item=><option key={`${item.x},${item.y}`} value={`${item.x},${item.y}`}>{item.x}, {item.y} · {t(`mapUI.${item.visibility}`)}{item.intel ? ` · ${t(`terrainNames.${item.intel.terrain}`)}` : ''}{item.intel?.camp ? ` · ${t(`npcKinds.${item.intel.camp.kind}`)}` : ''}</option>)}</select></label></div>
        {tile && <aside className="panel map-intelligence" aria-live="polite"><h2>{t('mapUI.coordinate',{x:tile.x,y:tile.y})}</h2><p>{t(`mapUI.${tile.visibility}`)}</p>
          {tile.intel ? <><h3>{t(`terrainNames.${tile.intel.terrain}`)}</h3>
            <p>{t('mapUI.resource')}: {tile.intel.resource ? t(`resourcesNames.${tile.intel.resource}`) : t('mapUI.none')}</p>
            {tile.intel.city && <><h3>{tile.intel.city.name}</h3><p>{t(`factions.${tile.intel.city.faction}`)}</p></>}
            {tile.intel.outpost && <><h3>{tile.intel.outpost.name}</h3><p>{t(`outpostKinds.${tile.intel.outpost.kind}`)} · {t('outpostUI.level', { level: tile.intel.outpost.level })}</p>
              <p>{t('outpostUI.owner', { name: tile.intel.outpost.owner.name })} · {t(`factions.${tile.intel.outpost.owner.faction}`)}</p></>}
            {tile.intel.camp && <section className="camp-intelligence"><h3>{t(`npcKinds.${tile.intel.camp.kind}`)}</h3>
              <p>{t(`npcPhases.${tile.intel.camp.phase}`)} · {t('npcUI.stage', { stage: tile.intel.camp.stage })}</p>
              <p className="muted">{t('npcUI.lastKnown')}</p>
              {tile.intel.camp.maximum_hp_milli != null && <><p>{t('bossUI.cooperation')}</p><p>{t('bossUI.health', { current: new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format((tile.intel.camp.remaining_hp_milli || 0) / 1000), maximum: new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(tile.intel.camp.maximum_hp_milli / 1000) })}</p></>}
              <ul>{Object.entries(tile.intel.camp.units).map(([unit,count]) => <li key={unit}>{t(`units.${unit}`)} ×{count}</li>)}</ul>
              {tile.intel.camp.next_change_us !== null && <p>{t('npcUI.nextChange', { time: gameDate(tile.intel.camp.next_change_us, i18n.language) })}</p>}
            </section>}
            {tile.observed_us !== null && <p className="muted">{t('mapUI.observed',{time:gameDate(tile.observed_us,i18n.language)})}</p>}
          </> : <p>{t('mapUI.unknownExplanation')}</p>}
          <ScoutDispatch key={JSON.stringify([key,tile.intel?.camp?.id,tile.intel?.camp?.phase])} city={city} identity={identity} command={command} x={tile.x} y={tile.y}
            campId={tile.intel?.camp?.id} campPhase={tile.intel?.camp?.phase}
            atHome={tile.x === data.origin.x && tile.y === data.origin.y} stale={actionStale}/>
          {city.outposts_available && tile.intel && !tile.intel.city && !tile.intel.camp && !tile.intel.outpost && <OutpostFounding
            key={`${city.world.id}:${tile.x}:${tile.y}`} city={city} identity={identity} command={command} x={tile.x} y={tile.y}
            terrain={tile.intel.terrain} resource={tile.intel.resource} stale={actionStale}/>}
        </aside>}</div></>}
    {city.outposts_available && <Outposts city={city} identity={identity} command={command} stale={stale} onInspect={inspect}/>}
    {city.field_supply_rules?.friendly && <FriendlySupply city={city} identity={identity} command={command} stale={stale} refreshing={refreshing}/>}
    <Missions city={city} identity={identity} onReport={onReport} command={command} stale={stale} refreshing={refreshing}/>
    <BossRewards city={city} identity={identity} command={command}/>
  </section>;
}
