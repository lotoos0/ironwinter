import { PrimaryActionButton } from '../design-system';
import { matchesQuote } from './world-map/mapTarget';
import { TravelEffects } from './TravelEffects';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity, type Outpost, type OutpostKind, type OutpostOperation } from '../api/client';
import { duration, ErrorNotice, gameDate } from './common';
import { parseQuantity } from './quantity';
import type { GameCommand } from './useCommand';

type Props = { city: City; identity: Identity; command: GameCommand; stale: boolean };

function useCarriers(city: City, identity: Identity) {
  const query = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), refetchInterval: 5000, retry: false });
  const available = query.data?.armies.filter(a => a.kind === 'field' && a.status === 'stationed' && a.units.length > 0) || [];
  return { query, available };
}

export function OutpostFounding({ city, identity, command, stale, x, y, terrain, resource }: Props & {
  x: number; y: number; terrain: string; resource: string | null;
}) {
  const { t, i18n } = useTranslation();
  const [name, setName] = useState('');
  const [selectedKind, setKind] = useState<OutpostKind>('mining');
  const [armyId, setArmy] = useState('');
  const { query: military, available } = useCarriers(city, identity);
  const army = available.find(a => a.id === armyId) || available[0];
  const kinds: OutpostKind[] = [];
  if (resource === 'coal' || resource === 'ore') kinds.push('mining');
  if (resource === 'oil') kinds.push('oil');
  kinds.push('military', 'logistics');
  if (terrain === 'dead_cities') kinds.push('research');
  if (terrain === 'thermal_valleys') kinds.push('thermal');
  const kind = kinds.includes(selectedKind) ? selectedKind : kinds[0];
  const centerLevel = city.plots.find(p => p.building === 'command_center')?.level || 1;
  const quote = useQuery({ queryKey: ['outpost-found-quote', identity.email, city.world.id, army?.id,
    army?.units, centerLevel, kind, x, y, Math.floor(city.clock.game_us / 3_600_000_000)],
    queryFn: () => api.foundingQuote(city.world.id, army!.id, kind, x, y),
    enabled: !!army && centerLevel >= 2 && !command.busy && !stale && !city.catching_up,
    retry: false, staleTime: 15000, refetchOnWindowFocus: false });
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  const blocked = command.busy || stale || city.catching_up || military.data?.catching_up ||
    !matchesQuote(quote.data, army?.id, {x,y}) || quote.isPlaceholderData || quote.isError || quote.isFetching || name.trim().length < 3 || name.trim().length > 64;
  return <section className="scout-dispatch"><h3>{t('outpostUI.found')}</h3>
    <p>{t('outpostUI.foundingExplanation')}</p><ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {centerLevel < 2 ? <p className="notice">{t('outpostUI.centerRequired')}</p> : !army ? <p>{t('missionUI.noArmy')}</p> : <>
      <label>{t('outpostUI.name')}<input value={name} maxLength={64} minLength={3} disabled={command.busy} onChange={e => setName(e.target.value)}/></label>
      <label>{t('outpostUI.kind')}<select value={kind} disabled={command.busy} onChange={e => setKind(e.target.value as OutpostKind)}>{kinds.map(k => <option key={k} value={k}>{t(`outpostKinds.${k}`)}</option>)}</select></label>
      <p className="muted">{t(`outpostDescriptions.${kind}`)}</p>
      <label>{t('outpostUI.carrier')}<select value={army.id} disabled={command.busy} onChange={e => setArmy(e.target.value)}>{available.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
      <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
      {quote.isFetching && <p role="status">{t('waiting')}</p>}
      {quote.data && matchesQuote(quote.data, army?.id, {x,y}) && <><p>{t('outpostUI.slots', { used: quote.data.used_slots, maximum: quote.data.maximum_slots })}</p>
        <p>{t('outpostUI.crewReservation', { count: quote.data.personnel, bulk: format(quote.data.personnel_bulk_milli) })}</p>
        <p>{t('missionUI.roundTrip', { duration: duration(quote.data.duration_us) })}</p><TravelEffects effects={quote.data.modifiers}/>
        <h4>{t('outpostUI.kit')}</h4><dl className="costs">{Object.entries(quote.data.kit_milli).map(([r,a]) => <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(a)}</dd></div>)}</dl>
        <h4>{t('outpostUI.startup')}</h4><dl className="costs">{Object.entries(quote.data.startup_milli).filter(([,a]) => a > 0).map(([r,a]) => <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(a)}</dd></div>)}</dl>
        <h4>{t('outpostUI.travelSupplies')}</h4><dl className="costs">{Object.entries(quote.data.cost).map(([r,a]) => <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(a)}</dd></div>)}</dl>
        <PrimaryActionButton disabled={!!blocked} onClick={() => command.run(`/worlds/${city.world.id}/outposts/found`, {
          army_id: army.id, kind, name: name.trim(), x, y, expected_revision: city.clock.revision,
        })}>{t('outpostUI.dispatchFounders')}</PrimaryActionButton></>}
    </>}
  </section>;
}

function OrderForm({ city, identity, command, stale, post, operation }: Props & { post: Outpost; operation: OutpostOperation }) {
  const { t, i18n } = useTranslation();
  const [armyId, setArmy] = useState('');
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const { query: military, available } = useCarriers(city, identity);
  const army = available.find(a => a.id === armyId) || available[0];
  const goods: Record<string, number> = {};
  let valid = true;
  if (operation === 'supply') for (const r of post.supply_resources) {
    const text = inputs[r] || '';
    if (!text.trim() || /^(0+)([.,]0{1,3})?$/.test(text.trim())) continue;
    const amount = parseQuantity(text);
    if (amount == null || amount > 1_000_000_000) valid = false;
    else goods[r] = amount;
  }
  if (operation === 'supply' && !Object.keys(goods).length) valid = false;
  const target = operation === 'upgrade' ? post.level + 1 : undefined;
  const quote = useQuery({ queryKey: ['outpost-order-quote', identity.email, city.world.id, post.id, post.level,
    operation, goods, army?.id, army?.units, Math.floor(city.clock.game_us / 3_600_000_000)],
    queryFn: () => api.outpostOrderQuote(city.world.id, army!.id, post.id, operation, goods, target),
    enabled: !!army && valid && !command.busy && !post.catching_up && !stale && !city.catching_up,
    retry: false, staleTime: 15000, refetchOnWindowFocus: false });
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  return <section className="panel"><h3>{t(`outpostOperations.${operation}`)} · {post.name}</h3>
    <p>{t('outpostUI.physicalExplanation')}</p><ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {!army ? <p>{t('missionUI.noArmy')}</p> : <>
      <label>{t('outpostUI.carrier')}<select value={army.id} disabled={command.busy} onChange={e => setArmy(e.target.value)}>{available.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
      {operation === 'supply' && <><p>{t('outpostUI.supplyHint')}</p>{post.supply_resources.map(r => <label key={r}>{t(`resourcesNames.${r}`)}<input inputMode="decimal" value={inputs[r] || ''} disabled={command.busy} onChange={e => setInputs(v => ({...v,[r]:e.target.value}))}/></label>)}</>}
      {operation === 'supply' && !valid && <p>{t('outpostUI.enterSupply')}</p>}
      <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
      {quote.isFetching && <p role="status">{t('waiting')}</p>}
      {valid && quote.data && <><p>{t('missionUI.roundTrip', { duration: duration(quote.data.duration_us) })}</p><TravelEffects effects={quote.data.modifiers}/>
        {Object.keys(quote.data.goods_milli).length > 0 && <><h4>{t(operation === 'upgrade' ? 'outpostUI.kit' : 'outpostUI.supplyCargo')}</h4><dl className="costs">{Object.entries(quote.data.goods_milli).map(([r,a]) => <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(a)}</dd></div>)}</dl></>}
        <h4>{t('outpostUI.travelSupplies')}</h4><dl className="costs">{Object.entries(quote.data.cost).map(([r,a]) => <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(a)}</dd></div>)}</dl>
        <button disabled={command.busy || stale || city.catching_up || post.catching_up || !!military.data?.catching_up || quote.isError || quote.isFetching}
          onClick={() => command.run(`/worlds/${city.world.id}/outposts/order`, {
            army_id: army.id, outpost_id: post.id, operation, goods, ...(target == null ? {} : {target_level:target}), expected_revision: city.clock.revision,
          })}>{t('outpostUI.dispatchOrder')}</button></>}
    </>}
  </section>;
}

export function Outposts({ city, identity, command, stale, onInspect }: Props & { onInspect: (x: number,y: number) => void }) {
  const { t, i18n } = useTranslation();
  const [selected, setSelected] = useState<{ id: string; operation: OutpostOperation } | null>(null);
  const listing = useQuery({ queryKey: ['game', identity.email, 'outposts', city.world.id],
    queryFn: () => api.outposts(city.world.id), refetchInterval: 5000, retry: false });
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  const chosen = listing.data?.posts.find(p => p.id === selected?.id);
  return <section className="mission-history"><h2>{t('outpostUI.title')}</h2><p>{t('outpostUI.overviewExplanation')}</p>
    <ErrorNotice error={listing.error} retry={() => void listing.refetch()}/>{listing.isPending && <p role="status">{t('waiting')}</p>}
    {listing.data && <p>{t('outpostUI.slots', { used: listing.data.used_slots, maximum: listing.data.maximum_slots })}</p>}
    {listing.data?.posts.length === 0 && <p className="notice">{t('outpostUI.empty')}</p>}
    <div className="mission-list">{listing.data?.posts.map(post => <article className="panel" key={post.id}>
      {(post.research_support_per_level_permille ?? 0) > 0 && <p>{t('outpostUI.researchSupport', { percent: (post.research_speed_permille ?? 0) / 10, maximum: Math.min(300, (post.research_support_per_level_permille ?? 0) * post.level) / 10 })}</p>}
      <h3>{post.name}</h3><p>{t(`outpostKinds.${post.kind}`)} · {t('outpostUI.level', {level:post.level})} · {post.x}, {post.y}</p>
      <p>{t(`outpostDescriptions.${post.kind}`)}</p><p>{t('outpostUI.crewOnSite', {count:post.crew})}</p>
      <p>{t('outpostUI.capacity', {amount:format(post.capacity_milli)})}</p>
      <p>{t('outpostUI.condition', {food:Math.round(post.rations_permille/10),heat:Math.round(post.heating_permille/10)})}</p>
      <p className="muted">{t('mapUI.observed', {time:gameDate(post.observed_us,i18n.language)})}</p>
      {post.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
      <div className="table-scroll" tabIndex={0} role="region" aria-label={t('outpostUI.remoteStocks')}><table><caption>{t('outpostUI.remoteStocks')}</caption><thead><tr><th>{t('mapUI.resource')}</th><th>{t('outpostUI.stock')}</th><th>{t('outpostUI.net')}</th><th>{t('outpostUI.reserve')}</th><th>{t('outpostUI.collectable')}</th></tr></thead>
        <tbody>{Object.entries(post.stocks_milli).map(([r,a]) => <tr key={r}><th scope="row">{t(`resourcesNames.${r}`)}</th><td>{format(a)}</td><td>{format(post.net_per_hour_milli[r] || 0)}</td><td>{format(post.protected_milli[r] || 0)}</td><td>{format(post.collectable_milli[r] || 0)}</td></tr>)}</tbody></table></div>
      {!post.upgrade_cost_milli && <p className="muted">{t(post.level >= post.maximum_level ? 'outpostUI.maximumLevel' : 'outpostUI.commandRequired', {level:post.level+1})}</p>}
      <div className="map-controls"><button className="secondary" onClick={() => onInspect(post.x,post.y)}>{t('outpostUI.inspect')}</button>
        {(['supply','collect','upgrade'] as const).map(operation => <button key={operation} className="secondary" disabled={command.busy || post.catching_up || (operation === 'upgrade' && !post.upgrade_cost_milli)}
          onClick={() => setSelected({id:post.id,operation})}>{t(`outpostOperations.${operation}`)}</button>)}</div>
    </article>)}</div>
    {chosen && selected && (selected.operation !== 'upgrade' || !!chosen.upgrade_cost_milli) && <OrderForm key={`${chosen.id}:${selected.operation}:${chosen.level}`} city={city} identity={identity} command={command} stale={stale || listing.isError}
      post={chosen} operation={selected.operation}/>}
  </section>;
}
