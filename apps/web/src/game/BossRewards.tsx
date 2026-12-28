import { TravelEffects } from './TravelEffects';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';

export function BossRewards({ city, identity, command }: { city: City; identity: Identity; command: GameCommand }) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState('');
  const [armyId, setArmy] = useState('');
  const rewards = useQuery({ queryKey: ['game', identity.email, 'boss-rewards', city.world.id, offset],
    queryFn: () => api.bossRewards(city.world.id, offset), refetchInterval: 5000, retry: false });
  const military = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), enabled: !!rewards.data?.length, refetchInterval: 5000, retry: false });
  const available = military.data?.armies.filter(a => a.kind === 'field' && a.status === 'stationed' && a.units.length > 0) || [];
  const army = available.find(a => a.id === armyId) || available[0];
  const reward = rewards.data?.find(r => r.id === selected);
  const quote = useQuery({ queryKey: ['boss-claim-quote', identity.email, city.world.id, reward?.id, army?.id, army?.units,
    Math.floor(city.clock.game_us / 3_600_000_000)], queryFn: () => api.bossClaimQuote(city.world.id, army!.id, reward!.id),
    enabled: !!army && !!reward && !reward.expired && Object.keys(reward.remaining_milli).length > 0 && !command.busy,
    retry: false, staleTime: 15000, refetchOnWindowFocus: false });
  const format = (milli: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(milli / city.quantity_scale);
  if (rewards.isPending) return <p role="status">{t('waiting')}</p>;
  if (!rewards.isError && !rewards.data?.length && offset === 0) return <p>{t('mapUI.noRewards')}</p>;
  return <section className="mission-history"><h2>{t('bossUI.rewards')}</h2>
    <p>{t('bossUI.collectionExplanation')}</p><ErrorNotice error={rewards.error} retry={() => void rewards.refetch()}/>
    <div className="mission-list">{rewards.data?.map(r => <article className="panel" key={r.id}>
      <h3>{t('bossUI.site', { x: r.position.x, y: r.position.y, generation: r.generation + 1 })}</h3>
      <p>{t(r.expired ? 'bossUI.expired' : 'bossUI.deadline', { time: gameDate(r.expires_us, i18n.language) })}</p>
      <h4>{t('bossUI.allocated')}</h4><ul>{Object.entries(r.original_milli).map(([resource, amount]) => <li key={resource}>{t(`resourcesNames.${resource}`)}: {format(amount)}</li>)}</ul>
      {Object.keys(r.remaining_milli).length > 0 ? <><h4>{t('bossUI.awaiting')}</h4><ul>{Object.entries(r.remaining_milli).map(([resource, amount]) => <li key={resource}>{t(`resourcesNames.${resource}`)}: {format(amount)}</li>)}</ul>
        {!r.expired && <button className="secondary" disabled={command.busy} onClick={() => setSelected(r.id)}>{t('bossUI.planPickup')}</button>}</> : <p>{t('bossUI.collected')}</p>}
    </article>)}</div>
    {reward && !reward.expired && Object.keys(reward.remaining_milli).length > 0 && <section className="panel">
      <h3>{t('bossUI.planPickup')}</h3><ErrorNotice error={military.error} retry={() => void military.refetch()}/>
      {!army ? <p>{t('missionUI.noArmy')}</p> : <><label>{t('missionUI.army')}<select value={army.id} disabled={command.busy} onChange={e => setArmy(e.target.value)}>{available.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
        <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
        {quote.isFetching && <p role="status">{t('waiting')}</p>}
        {quote.data && <><p>{t('missionUI.roundTrip', { duration: duration(quote.data.duration_us) })}</p><TravelEffects effects={quote.data.modifiers}/>
          <dl className="costs">{Object.entries(quote.data.cost).map(([resource, amount]) => <div key={resource}><dt>{t(`resourcesNames.${resource}`)}</dt><dd>{format(amount)}</dd></div>)}</dl>
          <button disabled={command.busy || city.catching_up || military.data?.catching_up || quote.isFetching || quote.isError}
            onClick={() => command.run(`/worlds/${city.world.id}/missions/boss-claim`, { army_id: army.id, reward_id: reward.id, expected_revision: city.clock.revision })}>{t('bossUI.dispatchPickup')}</button>
        </>}
      </>}
    </section>}
    {rewards.data && <Pagination offset={offset} count={rewards.data.length} size={25} onChange={setOffset}/>}
  </section>;
}
