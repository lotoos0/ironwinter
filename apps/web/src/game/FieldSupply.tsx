import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity, type Mission } from '../api/client';
import { duration, ErrorNotice, gameDate } from './common';
import { parseSupplyGoods } from './supplyQuantity';
import { TravelEffects } from './TravelEffects';
import type { GameCommand } from './useCommand';

export type SupplyTarget = { id: string; label: string; unavailable: boolean; catchingUp: boolean };

export function FieldSupply({ city, identity, target, command, stale, refreshing, close }: {
  city: City; identity: Identity; target: SupplyTarget; command: GameCommand; stale: boolean; refreshing: boolean; close: () => void;
}) {
  const { t, i18n } = useTranslation();
  const panel = useRef<HTMLElement>(null);
  const [armyId, setArmyId] = useState('');
  const [food, setFood] = useState('1');
  const [fuel, setFuel] = useState('0');
  const rules = city.field_supply_rules;
  const goods = rules ? parseSupplyGoods(food, fuel, rules.maximum_goods_milli) : null;
  const military = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), refetchInterval: 5000, retry: false });
  const armies = military.data?.armies.filter(army => army.kind === 'field' && army.status === 'stationed'
    && army.units.some(stack => stack.count > 0)) || [];
  const army = armies.find(item => item.id === armyId);
  const unavailable = command.busy || stale || city.catching_up || target.catchingUp || military.isError
    || !!military.data?.catching_up || target.unavailable;
  const enabled = !!rules && !!army && !!goods && !unavailable;
  const quote = useQuery({ queryKey: ['game', identity.email, 'supply-quote', city.world.id, target.id, army?.id, goods],
    queryFn: () => api.supplyQuote(city.world.id, target.id, army!.id, goods!),
    enabled, refetchInterval: 10000, retry: false, refetchOnWindowFocus: false });
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  const expired = !!quote.data && quote.data.meeting_us <= city.clock.game_us;
  const affordable = goods && quote.data && (['food', 'fuel'] as const).every(r =>
    goods[r] + (quote.data!.cost[r] || 0) <= city.balances[r]);
  const blocked = unavailable || refreshing || military.isFetching || !enabled || quote.isFetching || quote.isError
    || !quote.data || expired || !affordable;
  useEffect(() => { panel.current?.focus(); panel.current?.scrollIntoView({ block: 'start' }); }, []);
  return <section ref={panel} tabIndex={-1} className="panel field-supply" aria-label={t('fieldSupplyUI.title')}>
    <div className="section-heading"><h3>{t('fieldSupplyUI.title')} · {target.label}</h3>
      <button className="secondary" disabled={command.busy} onClick={close}>{t('close')}</button></div>
    <p>{t('fieldSupplyUI.explanation')}</p><p className="notice">{t(rules?.friendly ? 'fieldSupplyUI.friendlyRisk' : 'fieldSupplyUI.risk')}</p>
    {rules && <p>{t('fieldSupplyUI.limits', { quantity: format(rules.maximum_goods_milli), stages: rules.maximum_rendezvous_steps,
      wait: duration(rules.maximum_wait_seconds * 1_000_000 / city.clock.speed) })}</p>}
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {military.isPending && <p role="status">{t('waiting')}</p>}
    {!military.isPending && !armies.length && <p className="notice">{t('fieldSupplyUI.noCourier')}</p>}
    <label>{t('fieldSupplyUI.courier')}<select value={army?.id || ''} disabled={command.busy} onChange={event => setArmyId(event.target.value)}>
      <option value="">{t('fieldSupplyUI.chooseCourier')}</option>{armies.map(row => <option value={row.id} key={row.id}>{row.name}</option>)}
    </select></label>
    <div className="field-supply-inputs">{(['food', 'fuel'] as const).map(resource => <label key={resource}>
      {t('fieldSupplyUI.load', { resource: t(`resourcesNames.${resource}`) })}
      <input inputMode="decimal" value={resource === 'food' ? food : fuel} disabled={command.busy}
        aria-invalid={!goods} onChange={event => (resource === 'food' ? setFood : setFuel)(event.target.value)}/>
    </label>)}</div>
    {!goods && <p className="notice">{t('fieldSupplyUI.quantityHelp')}</p>}
    {enabled && quote.isPending && <p role="status">{t('waiting')}</p>}
    {enabled && <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>}
    {enabled && goods && quote.data && <>
      <p>{t(quote.data.recipient_phase === 'reinforcement' ? 'fieldSupplyUI.stationMeeting' : quote.data.recipient_phase === 'patrol' ? 'interceptionUI.supplyMeeting' : 'fieldSupplyUI.meeting', { x: quote.data.target.x, y: quote.data.target.y, stage: quote.data.recipient_step,
        time: gameDate(quote.data.meeting_us, i18n.language) })}</p>
      {quote.data.patrol_expires_us != null && <p>{t('interceptionUI.expires', { time: gameDate(quote.data.patrol_expires_us, i18n.language) })}</p>}
      {quote.data.reinforcement_expires_us != null && <p>{t('fieldSupplyUI.stationExpires', { time: gameDate(quote.data.reinforcement_expires_us, i18n.language) })}</p>}
      <p>{t('fieldSupplyUI.travel', { outward: duration(quote.data.outward_us / city.clock.speed),
        total: duration(quote.data.duration_us / city.clock.speed) })}</p>
      <p>{t('fieldSupplyUI.capacity', { loaded: format(goods.food + goods.fuel + Object.values(quote.data.cost).reduce((a, b) => a + b, 0)),
        capacity: format(quote.data.cargo_milli) })}</p>
      <h4>{t('fieldSupplyUI.reservation')}</h4><dl className="cost-list">{(['food', 'fuel'] as const).map(r =>
        <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(goods[r] + (quote.data!.cost[r] || 0))}</dd></div>)}</dl>
      <p>{t('fieldSupplyUI.provisions', { food: format(quote.data.cost.food || 0), fuel: format(quote.data.cost.fuel || 0) })}</p>
      <TravelEffects effects={quote.data.modifiers}/>
      {!affordable && <p className="shortage">{t('errors.insufficient_resources')}</p>}
      {expired && <p role="status" className="notice">{t('fieldSupplyUI.expired')}</p>}
      <button disabled={blocked} onClick={() => {
        if (window.confirm(t('fieldSupplyUI.confirm'))) command.run(`/worlds/${city.world.id}/missions/supply`, {
          recipient_id: target.id, army_id: army!.id, goods, expected_revision: city.clock.revision,
        }, close);
      }}>{t('fieldSupplyUI.dispatch')}</button>
    </>}
  </section>;
}

export function SupplyReceipt({ mission, city }: { mission: Mission; city: City }) {
  const { t, i18n } = useTranslation();
  const receipt = mission.field_supply;
  if (!receipt) return null;
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  return <section className="field-supply-receipt" aria-label={t('fieldSupplyUI.receipt')}>
    <h4>{t('fieldSupplyUI.receipt')}</h4><p>{t(`fieldSupplyOutcomes.${receipt.outcome}`)}</p>
    <p>{t(receipt.recipient_phase === 'reinforcement' ? 'fieldSupplyUI.stationMeeting' : receipt.recipient_phase === 'patrol' ? 'interceptionUI.supplyMeeting' : 'fieldSupplyUI.meeting', { x: receipt.target.x, y: receipt.target.y, stage: receipt.recipient_step,
      time: gameDate(receipt.meeting_us, i18n.language) })}</p>
    {receipt.reinforcement_expires_us != null && <p>{t('fieldSupplyUI.stationExpires', { time: gameDate(receipt.reinforcement_expires_us, i18n.language) })}</p>}
    <h4>{t('fieldSupplyUI.loaded')}</h4><ul>{Object.entries(receipt.goods_milli).filter(([, amount]) => amount > 0)
      .map(([r, amount]) => <li key={r}>{t(`resourcesNames.${r}`)}: {format(amount)}</li>)}</ul>
    <h4>{t('fieldSupplyUI.accepted')}</h4>
    {Object.values(receipt.accepted_milli).some(amount => amount > 0) ? <ul>{Object.entries(receipt.accepted_milli).filter(([, amount]) => amount > 0)
      .map(([r, amount]) => <li key={r}>{t(`resourcesNames.${r}`)}: {format(amount)}</li>)}</ul> : <p>{t('fieldSupplyUI.noTransfer')}</p>}
    {receipt.settled_us != null && <p>{t('fieldSupplyUI.settled', { time: gameDate(receipt.settled_us, i18n.language) })}</p>}
  </section>;
}
