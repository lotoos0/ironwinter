import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import { ErrorNotice, gameDate, Pagination } from './common';

export function Raids({ city, identity, onReport, onInspect }: {
  city: City; identity: Identity; onReport: (id: string) => void; onInspect: (x: number, y: number) => void;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const query = useQuery({ queryKey: ['game', identity.email, 'raids', city.world.id, offset],
    queryFn: () => api.raids(city.world.id, offset), refetchInterval: 5000, retry: false });
  if (!query.isError && query.data && !query.data.rules) return <p>{t('mapUI.noRaids')}</p>;
  const rules = query.data?.rules;
  const format = (milli: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(milli / city.quantity_scale);
  return <section className="mission-history"><h2>{t('raidUI.title')}</h2>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {rules && <p>{t('raidUI.rules', { grace: rules.grace_real_hours, warning: rules.warning_real_hours })}</p>}
    {query.data?.raids.length === 0 && <p>{t('raidUI.empty')}</p>}
    <div className="mission-list">{query.data?.raids.map(raid => <article className="panel" key={raid.id}>
      <h3>{t(`raidPhases.${raid.phase}`)}</h3>
      {raid.phase !== 'completed' && <p>{t(`raidUI.due.${raid.phase}`, { time: gameDate(raid.due_us, i18n.language) })}</p>}
      {raid.phase === 'warning' && <p className="notice">{t('raidUI.response')}</p>}
      {raid.origin && <button className="secondary" onClick={() => onInspect(raid.origin!.x, raid.origin!.y)}>{t('raidUI.inspect', raid.origin)}</button>}
      {Object.keys(raid.units).length > 0 && <ul>{Object.entries(raid.units).map(([unit, count]) => <li key={unit}>{t(`units.${unit}`)} ×{count}</li>)}</ul>}
      {raid.outcome && <p>{t(`raidOutcomes.${raid.outcome}`)}</p>}
      {Object.keys(raid.resources_lost_milli).length > 0 && <><h4>{t('raidUI.losses')}</h4><ul>
        {Object.entries(raid.resources_lost_milli).map(([resource, amount]) => <li key={resource}>{t(`resourcesNames.${resource}`)}: {format(amount)}</li>)}</ul></>}
      {raid.battle_id && <button className="secondary" onClick={() => onReport(raid.battle_id!)}>{t('expeditionUI.report')}</button>}
    </article>)}</div>
    {query.data && <Pagination offset={offset} count={query.data.raids.length} size={25} onChange={setOffset}/>}
  </section>;
}
