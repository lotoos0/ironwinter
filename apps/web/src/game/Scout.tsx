import { PrimaryActionButton } from '../design-system';
import { matchesQuote } from './world-map/mapTarget';
import { TravelEffects } from './TravelEffects';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';
import { FieldSupply, SupplyReceipt } from './FieldSupply';

export function ScoutDispatch({ city, identity, command, x, y, atHome, stale, campId, campPhase }: {
  city: City; identity: Identity; command: GameCommand; x: number; y: number; atHome: boolean; stale: boolean; campId?: string; campPhase?: string;
}) {
  const { t, i18n } = useTranslation();
  const [armyId, setArmy] = useState('');
  const [mode, setMode] = useState('scout');
  const fighting = mode === 'expedition' && !!campId && campPhase === 'active';
  const military = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), refetchInterval: 5000, retry: false });
  const available = military.data?.armies.filter(army => army.kind === 'field' && army.status === 'stationed' && army.units.length > 0) || [];
  const army = available.find(item => item.id === armyId) || available[0];
  const quote = useQuery({ queryKey: ['mission-quote', identity.email, city.world.id, army?.id, army?.units,
    Math.floor(city.clock.game_us / 3_600_000_000), x, y, fighting, campId],
    queryFn: () => fighting ? api.expeditionQuote(city.world.id, army!.id, campId!) : api.missionQuote(city.world.id, army!.id, x, y), enabled: !!army && !atHome && !stale && !city.catching_up && !command.busy,
    retry: false, staleTime: 15000, refetchOnWindowFocus: false });
  const format = (milli: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(milli / city.quantity_scale);
  const blocked = command.busy || stale || military.isError || !!military.data?.catching_up || city.catching_up || !matchesQuote(quote.data, army?.id, {x,y}) || quote.isPlaceholderData || quote.isError || quote.isFetching;
  return <section className="scout-dispatch"><h3>{t(fighting ? 'expeditionUI.attack' : 'missionUI.scout')}</h3>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {military.isPending && <p role="status">{t('waiting')}</p>}
    {atHome ? <p>{t('missionUI.chooseDestination')}</p> : !army ? <p>{t(military.data?.armies.some(item => item.kind === 'field' && item.status === 'deployed') ? 'missionUI.away' : 'missionUI.noArmy')}</p> : <>
      {campId && campPhase === 'active' && <label>{t('expeditionUI.operation')}<select value={fighting ? 'expedition' : 'scout'} disabled={command.busy} onChange={event => setMode(event.target.value)}>
        <option value="scout">{t('missionUI.scout')}</option><option value="expedition">{t('expeditionUI.attack')}</option></select></label>}
      <label>{t('missionUI.army')}<select value={army.id} disabled={command.busy} onChange={event => setArmy(event.target.value)}>{available.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
      {quote.isPending && <p role="status">{t('waiting')}</p>}
      {quote.data && matchesQuote(quote.data, army?.id, {x,y}) && <><p>{t('missionUI.roundTrip', { duration: duration(quote.data.duration_us) })}</p><TravelEffects effects={quote.data.modifiers}/>
        <p>{t('missionUI.vision', { radius: quote.data.vision, speed: quote.data.speed })}</p>
        <dl className="costs">{Object.entries(quote.data.cost).map(([resource, cost]) => <div key={resource}><dt>{t(`resourcesNames.${resource}`)}</dt><dd>{format(cost)}</dd></div>)}</dl>
        <p className="muted">{t('missionUI.supplyExplanation')}</p>
        {fighting && <p className="notice">{t('expeditionUI.warning')}</p>}
        <PrimaryActionButton disabled={blocked} onClick={() => {
          if (fighting) {
            if (window.confirm(t('expeditionUI.confirm'))) command.run(`/worlds/${city.world.id}/missions/expedition`, {
              army_id: army.id, camp_id: campId, confirm_losses: true, expected_revision: city.clock.revision,
            });
          } else command.run(`/worlds/${city.world.id}/missions/scout`, { army_id: army.id, x, y, expected_revision: city.clock.revision });
        }}>{t(fighting ? 'expeditionUI.dispatch' : 'missionUI.dispatch')}</PrimaryActionButton>
      </>}
    </>}
  </section>;
}

export function Missions({ city, identity, onReport, command, stale = false, refreshing = false }: {
  city: City; identity: Identity; onReport: (id: string) => void; command: GameCommand; stale?: boolean; refreshing?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [supplyTarget, setSupplyTarget] = useState<string | null>(null);
  const missions = useQuery({ queryKey: ['game', identity.email, 'missions', city.world.id, offset],
    queryFn: () => api.missions(city.world.id, offset), refetchInterval: 5000, retry: false });
  const format = (milli: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(milli / city.quantity_scale);
  const target = missions.data?.find(row => row.id === supplyTarget && row.status !== 'completed'
    && row.kind !== 'field_supply' && row.recall_requested_us == null);
  return <section className="mission-history"><h2>{t('missionUI.title')}</h2>
    <ErrorNotice error={missions.error} retry={() => void missions.refetch()}/>
    {missions.isPending && <p role="status">{t('waiting')}</p>}
    {missions.data?.length === 0 && <p className="notice">{t('missionUI.empty')}</p>}
    {city.field_supply_available && target && <FieldSupply key={target.id} target={{ id: target.id, label: target.army_name,
      unavailable: target.status === 'completed' || target.recall_requested_us != null, catchingUp: target.catching_up }} city={city} identity={identity} command={command}
      stale={stale || missions.isError} refreshing={refreshing || missions.isFetching} close={() => setSupplyTarget(null)}/>}
    {supplyTarget && !target && missions.data && <div role="status" className="notice"><p>{t('fieldSupplyUI.targetGone')}</p>
      <button className="secondary" disabled={command.busy} onClick={() => setSupplyTarget(null)}>{t('close')}</button></div>}
    <div className="mission-list">{missions.data?.map(mission => <article className="panel" data-mission-id={mission.id} key={mission.id}>
      <p className="eyebrow">{t(`missionKinds.${mission.kind}`)}</p>
      <div className="section-heading"><h3>{mission.army_name}</h3><strong>{
        mission.escort_phase === 'approach' || mission.escort_phase === 'following' ? t(`escortUI.${mission.escort_phase}`) :
        mission.reinforcement?.phase === 'station' ? t('reinforcementUI.stationed') :
        mission.patrolling ? t('interceptionPhases.patrol') :
        t(`missionStates.${mission.outcome === 'destroyed' ? 'destroyed' : mission.status}`)
      }</strong></div>
      <p>{t(mission.kind === 'escort' ? 'escortUI.rendezvous' : 'missionUI.destination', { x: mission.target.x, y: mission.target.y })} · {t('missionUI.progress', { done: mission.step, total: mission.total_steps })}</p>
      {(mission.personnel || 0) > 0 && <p>{t('outpostUI.crewInTransit', { count: mission.personnel })}</p>}
      {(mission.lost_personnel || 0) > 0 && <p className="shortage">{t('outpostUI.crewLost', { count: mission.lost_personnel })}</p>}
      <TravelEffects effects={mission.modifiers}/>
      {mission.status !== 'completed' && <><p>{t('missionUI.position', { x: mission.position.x, y: mission.position.y })}</p>
        <p>{t(mission.reinforcement?.phase === 'station' ? 'reinforcementUI.nextCheck' : mission.patrolling ? 'interceptionUI.nextCheck' : mission.rail_blocked ? 'missionUI.trackCheck' : 'missionUI.nextArrival', { time: gameDate(mission.next_due_us, i18n.language) })}</p>
        {mission.return_us != null && <p>{t('missionUI.plannedReturn', { time: gameDate(mission.return_us, i18n.language) })}</p>}
        {mission.rail_blocked && <p role="status" className="notice">{t('missionUI.railWaiting')}</p>}
        <p>{t('missionUI.carried', { food: format(mission.supplies_milli.food), fuel: format(mission.supplies_milli.fuel) })}</p>
      </>}
      {mission.reinforcement?.arrived_us != null && <p>{t('reinforcementUI.arrived', { time: gameDate(mission.reinforcement.arrived_us, i18n.language) })}</p>}
      {mission.reinforcement?.expires_us != null && <p>{t('reinforcementUI.deadline', { time: gameDate(mission.reinforcement.expires_us, i18n.language) })}</p>}
      {mission.reinforcement?.closed_us != null && <p>{t('reinforcementUI.closed', { time: gameDate(mission.reinforcement.closed_us, i18n.language) })} · {t(`reinforcementOutcomes.${mission.reinforcement.outcome}`)}</p>}
      {mission.catching_up && <p role="status" className="notice">{t('catchingUp')}</p>}
      {mission.recall_requested_us != null && mission.recalled_us == null && <p role="status" className="notice">{t('missionUI.recallPending')}</p>}
      {mission.status === 'outbound' && mission.recall_requested_us == null && <button className="secondary"
        disabled={command.busy || stale || refreshing || missions.isError || missions.isFetching || city.catching_up || mission.catching_up} onClick={() => {
          if (window.confirm(t(mission.reinforcement?.phase === 'station' ? 'reinforcementUI.recallConfirm' : mission.patrolling ? 'interceptionUI.recallConfirm' : 'missionUI.recallConfirm'))) command.run(`/worlds/${city.world.id}/missions/${mission.id}/recall`, { expected_revision: city.clock.revision });
        }}>{t('missionUI.recall')}</button>}
      {city.field_supply_available && mission.status !== 'completed' && mission.kind !== 'field_supply' && mission.recall_requested_us == null
        && <button className="secondary" disabled={command.busy || stale || missions.isError || refreshing || missions.isFetching || city.catching_up || mission.catching_up}
          onClick={() => setSupplyTarget(mission.id)}>{t('fieldSupplyUI.plan')}</button>}
      {mission.outcome && mission.outcome !== 'returned' && !mission.outcome.startsWith('field_supply_')
        && !(mission.kind === 'reinforce' && mission.reinforcement?.outcome)
        && <p className={mission.outcome === 'destroyed' ? 'shortage' : ''}>{t(`expeditionOutcomes.${mission.outcome}`)}</p>}
      <SupplyReceipt mission={mission} city={city}/>
      {mission.supply_shortage && mission.status !== 'completed' && <p className="notice">{t('expeditionUI.shortage')}</p>}
      {mission.status === 'completed' && mission.outcome !== 'destroyed' && <p>{t(mission.kind === 'reinforce' ? 'reinforcementUI.returned' : 'missionUI.returned', { food: format(mission.returned_milli.food || 0), fuel: format(mission.returned_milli.fuel || 0) })}</p>}
      {Object.keys(mission.carried_loot_milli || {}).length > 0 && <><h4>{t(mission.kind === 'field_supply' ? 'fieldSupplyUI.carried' : mission.kind === 'market_delivery' ? 'marketUI.carriedGoods' : mission.cargo_reason === 'mission_cargo_return' ? 'outpostUI.carriedMaterials' : mission.cargo_reason === 'outpost_collection' ? 'outpostUI.carriedProduction' : 'expeditionUI.carriedLoot')}</h4><ul>{Object.entries(mission.carried_loot_milli || {}).map(([r,a]) => <li key={r}>{t(`resourcesNames.${r}`)}: {format(a)}</li>)}</ul></>}
      {Object.keys(mission.delivered_loot_milli || {}).length > 0 && <><h4>{t(mission.kind === 'field_supply' ? 'fieldSupplyUI.returned' : mission.kind === 'market_delivery' ? 'marketUI.returnedGoods' : mission.cargo_reason === 'mission_cargo_return' ? 'outpostUI.returnedMaterials' : mission.cargo_reason === 'outpost_collection' ? 'outpostUI.deliveredProduction' : 'expeditionUI.deliveredLoot')}</h4><ul>{Object.entries(mission.delivered_loot_milli || {}).map(([r,a]) => <li key={r}>{t(`resourcesNames.${r}`)}: {format(a)}</li>)}</ul></>}
      {Object.values(mission.abandoned_milli || {}).some(amount => amount > 0) && <><h4>{t('expeditionUI.abandoned')}</h4><ul>{Object.entries(mission.abandoned_milli || {}).filter(([,a]) => a > 0).map(([r,a]) => <li key={r}>{t(`resourcesNames.${r}`)}: {format(a)}</li>)}</ul></>}
      {(['carried', 'delivered', 'abandoned'] as const).map(group => {
        const items = mission.equipment_cargo?.[group] || {};
        return Object.keys(items).length > 0 && <section key={group}><h4>{t(`equipmentUI.${group}Items`)}</h4>
          <ul>{Object.entries(items).map(([item, count]) => <li key={item}>{t(`commanderItems.${item}`)}: {count}</li>)}</ul>
        </section>;
      })}
      {mission.battle_id && <button className="secondary" onClick={() => onReport(mission.battle_id!)}>{t('expeditionUI.report')}</button>}
    </article>)}</div>
    {missions.data && <Pagination offset={offset} count={missions.data.length} size={25} onChange={next => {setOffset(next);setSupplyTarget(null);}}/>}
  </section>;
}
