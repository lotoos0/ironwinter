import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';

export function ScoutDispatch({ city, identity, command, x, y, atHome, stale }: {
  city: City; identity: Identity; command: GameCommand; x: number; y: number; atHome: boolean; stale: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [armyId, setArmy] = useState('');
  const military = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), refetchInterval: 5000, retry: false });
  const available = military.data?.armies.filter(army => army.kind === 'field' && army.status === 'stationed' && army.units.length > 0) || [];
  const army = available.find(item => item.id === armyId) || available[0];
  const quote = useQuery({ queryKey: ['mission-quote', identity.email, city.world.id, army?.id, army?.units,
    Math.floor(city.clock.game_us / 3_600_000_000), x, y],
    queryFn: () => api.missionQuote(city.world.id, army!.id, x, y), enabled: !!army && !atHome && !command.busy,
    retry: false, staleTime: 15000, refetchOnWindowFocus: false });
  const format = (milli: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(milli / city.quantity_scale);
  const blocked = command.busy || stale || military.isError || !!military.data?.catching_up || city.catching_up || !quote.data || quote.isError || quote.isFetching;
  return <section className="scout-dispatch"><h3>{t('missionUI.scout')}</h3>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {military.isPending && <p role="status">{t('waiting')}</p>}
    {atHome ? <p>{t('missionUI.chooseDestination')}</p> : !army ? <p>{t(military.data?.armies.some(item => item.kind === 'field' && item.status === 'deployed') ? 'missionUI.away' : 'missionUI.noArmy')}</p> : <>
      <label>{t('missionUI.army')}<select value={army.id} disabled={command.busy} onChange={event => setArmy(event.target.value)}>{available.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
      {quote.isPending && <p role="status">{t('waiting')}</p>}
      {quote.data && <><p>{t('missionUI.roundTrip', { duration: duration(quote.data.duration_us) })}</p>
        <p>{t('missionUI.vision', { radius: quote.data.vision, speed: quote.data.speed })}</p>
        <dl className="costs">{Object.entries(quote.data.cost).map(([resource, cost]) => <div key={resource}><dt>{t(`resourcesNames.${resource}`)}</dt><dd>{format(cost)}</dd></div>)}</dl>
        <p className="muted">{t('missionUI.supplyExplanation')}</p>
        <button disabled={blocked} onClick={() => command.run(`/worlds/${city.world.id}/missions/scout`, {
          army_id: army.id, x, y, expected_revision: city.clock.revision,
        })}>{t('missionUI.dispatch')}</button>
      </>}
    </>}
  </section>;
}

export function Missions({ city, identity }: { city: City; identity: Identity }) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const missions = useQuery({ queryKey: ['game', identity.email, 'missions', city.world.id, offset],
    queryFn: () => api.missions(city.world.id, offset), refetchInterval: 5000, retry: false });
  const format = (milli: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(milli / city.quantity_scale);
  return <section className="mission-history"><h2>{t('missionUI.title')}</h2>
    <ErrorNotice error={missions.error} retry={() => void missions.refetch()}/>
    {missions.isPending && <p role="status">{t('waiting')}</p>}
    {missions.data?.length === 0 && <p className="notice">{t('missionUI.empty')}</p>}
    <div className="mission-list">{missions.data?.map(mission => <article className="panel" key={mission.id}>
      <div className="section-heading"><h3>{mission.army_name}</h3><strong>{t(`missionStates.${mission.status}`)}</strong></div>
      <p>{t('missionUI.destination', { x: mission.target.x, y: mission.target.y })} · {t('missionUI.progress', { done: mission.step, total: mission.total_steps })}</p>
      {mission.status !== 'completed' && <><p>{t('missionUI.position', { x: mission.position.x, y: mission.position.y })}</p>
        <p>{t('missionUI.nextArrival', { time: gameDate(mission.next_due_us, i18n.language) })}</p>
        <p>{t('missionUI.plannedReturn', { time: gameDate(mission.return_us, i18n.language) })}</p>
        <p>{t('missionUI.carried', { food: format(mission.supplies_milli.food), fuel: format(mission.supplies_milli.fuel) })}</p>
      </>}
      {mission.catching_up && <p role="status" className="notice">{t('catchingUp')}</p>}
      {mission.status === 'completed' && <p>{t('missionUI.returned', { food: format(mission.returned_milli.food || 0), fuel: format(mission.returned_milli.fuel || 0) })}</p>}
    </article>)}</div>
    {missions.data && <Pagination offset={offset} count={missions.data.length} size={25} onChange={setOffset}/>}
  </section>;
}
