import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';

export function CityAttacks({ city, identity, command, target, blocked, onReport }: {
  city: City; identity: Identity; command: GameCommand; target: string; blocked: boolean; onReport: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const wid = city.world.id;
  const [army, setArmy] = useState('');
  const military = useQuery({ queryKey: ['game', identity.email, 'military', wid],
    queryFn: () => api.military(wid), refetchInterval: 3000, retry: false });
  const armies = military.data?.armies.filter(a => a.kind === 'field' && a.status === 'stationed' && a.units.some(u => u.count > 0)) || [];
  const eligible = armies.some(a => a.id === army);
  const quote = useQuery({ queryKey: ['game', identity.email, 'city-attack-quote', wid, army, target, city.clock.revision],
    queryFn: () => api.cityAttackQuote(wid, army, target), enabled: !!target && eligible && !command.busy,
    refetchInterval: 5000, retry: false });
  const disabled = blocked || command.busy || city.catching_up || military.isError || military.isFetching
    || !!military.data?.catching_up || !eligible || !target || quote.isError || quote.isFetching || !quote.data
    || quote.data.world_revision !== city.clock.revision;
  const alliance = useQuery({ queryKey: ['game', identity.email, 'alliance', wid, 0],
    queryFn: () => api.alliance(wid, 0), enabled: !!city.alliance_available, refetchInterval: 10000, retry: false });
  const roster = city.alliance_available && !alliance.isError ? alliance.data?.roster : undefined;
  const waves = useQuery({
    queryKey: ['game', identity.email, 'waves', wid, roster?.alliance_id, roster?.revision, target],
    queryFn: () => api.attackWaves(wid, target),
    enabled: !!roster && !!target && !command.busy,
    refetchInterval: 5000, retry: false });
  const operation = roster && !waves.isError && waves.data?.alliance_id === roster.alliance_id
    && waves.data.alliance_revision === roster.revision ? waves.data : undefined;
  function dispatch(coordinated: boolean) {
    if (disabled || !quote.data) return;
    if (coordinated && (!operation || waves.isFetching || !(operation.can_start || operation.can_join))) return;
    const warning = t('cityAttackUI.confirm', { name: quote.data.target_city_name });
    if (window.confirm(coordinated ? warning + '\n' + t('cityAttackUI.share') : warning)) {
      const body: components['schemas']['AttackCommand'] = { army_id: army, target_city_id: target,
        confirm_losses: true, expected_pair_revision: quote.data.pair_revision, expected_revision: quote.data.world_revision };
      if (coordinated && operation) {
        command.run(`/worlds/${wid}/alliances/waves`, { ...body, alliance_id: operation.alliance_id,
          expected_alliance_revision: operation.alliance_revision, operation_id: operation.operation_id,
        } satisfies components['schemas']['WaveCommand']);
      } else command.run(`/worlds/${wid}/missions/city-attack`, body);
    }
  }
  return <section className="panel" aria-label={t('cityAttackUI.title')}><h2>{t('cityAttackUI.title')}</h2>
    <p>{t('cityAttackUI.rules', { cap: (city.city_combat_rules?.loot_permille || 0) / 10,
      limit: city.city_combat_rules?.maximum_active_orders })}</p>
    <p className="notice">{t('cityAttackUI.warning')}</p>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    <label>{t('cityAttackUI.army')}<select value={eligible ? army : ''} disabled={command.busy} onChange={e => setArmy(e.target.value)}>
      <option value="">{t('cityAttackUI.chooseArmy')}</option>
      {armies.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
    </select></label>
    {!target && <p>{t('cityAttackUI.chooseTarget')}</p>}
    {target && <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>}
    {target && eligible && quote.isPending && <p role="status">{t('waiting')}</p>}
    {quote.data && target && eligible && <div className="notice">
      <h3>{quote.data.target_city_name}</h3>
      <p>{t('cityAttackUI.travel', { outward: duration(quote.data.outward_us), total: duration(quote.data.duration_us) })}</p>
      {Object.entries(quote.data.cost).map(([resource, amount]) => <p key={resource}>
        {t(`resourcesNames.${resource}`)}: {new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / 1000)}</p>)}
    </div>}
    <button disabled={disabled} onClick={() => dispatch(false)}>{t('cityAttackUI.dispatch')}</button>
    {roster && target && <section className="rail-card">
      <h3>{t('cityAttackUI.waves')}</h3>
      <p>{t('cityAttackUI.waveRules')}</p>
      <ErrorNotice error={waves.error} retry={() => void waves.refetch()}/>
      {waves.isPending && <p role="status">{t('waiting')}</p>}
      {operation?.waves.map((wave, i) => <p key={i}>
        <strong>{wave.city_name}{wave.is_lead && ' · ' + t('cityAttackUI.lead')}</strong>
        {' · '}{t('cityAttackUI.planned', { time: gameDate(wave.scheduled_arrival_us, i18n.language) })}
      </p>)}
      {operation && (operation.can_start || operation.can_join
        ? <button disabled={disabled || waves.isFetching} onClick={() => dispatch(true)}>
            {operation.can_start ? t('cityAttackUI.startWave') : t('cityAttackUI.joinWave')}
          </button>
        : <p>{operation.operation_id ? t('cityAttackUI.committed') : t('cityAttackUI.noWave')}</p>)}
    </section>}
    <p>{t('cityAttackUI.returnHelp')}</p>
    <AttackHistory city={city} identity={identity} direction="outgoing" onReport={onReport}/>
    <AttackHistory city={city} identity={identity} direction="incoming" onReport={onReport}/>
  </section>;
}

function AttackHistory({ city, identity, direction, onReport }: {
  city: City; identity: Identity; direction: 'outgoing' | 'incoming'; onReport: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const query = useQuery({ queryKey: ['game', identity.email, 'city-attacks', city.world.id, direction, offset],
    queryFn: () => api.cityAttacks(city.world.id, direction, offset), refetchInterval: 5000, retry: false });
  return <section aria-label={t(`cityAttackUI.${direction}`)}><h3>{t(`cityAttackUI.${direction}`)}</h3>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {query.data?.length === 0 && <p>{t('cityAttackUI.empty')}</p>}
    {query.data?.map(row => <article className="rail-card" key={row.mission_id}>
      <h4>{row.other_city_name}</h4>
      <p>{t('cityAttackUI.planned', { time: gameDate(row.scheduled_arrival_us, i18n.language) })}</p>
      <p>{t(`cityAttackOutcomes.${row.outcome || 'pending'}`)}</p>
      {row.battle_id && <button className="secondary" disabled={query.isError || query.isFetching}
        onClick={() => onReport(row.battle_id!)}>{t('expeditionUI.report')}</button>}
    </article>)}
    <Pagination offset={offset} count={query.data?.length || 0} size={25} onChange={setOffset}/>
  </section>;
}
