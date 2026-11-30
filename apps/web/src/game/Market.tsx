import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import type { GameCommand } from './useCommand';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import { TravelEffects } from './TravelEffects';
import { MAX_TRADE_MILLI, parseTradeQuantity, quotePayment } from './marketQuantity';

type State = components['schemas']['MarketView'];
type Offer = components['schemas']['OfferView'];
const resources = ['coal', 'oil', 'ore', 'steel', 'fuel', 'food', 'components'] as const;

export function Market({ city, identity, command, stale, onCity, onMilitary }: {
  city: City; identity: Identity; command: GameCommand; stale: boolean; onCity: () => void; onMilitary: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [resource, setResource] = useState('');
  const [bookPage, setBookPage] = useState(0);
  const [ownPage, setOwnPage] = useState(0);
  const [orderPage, setOrderPage] = useState(0);
  const [selectedOrder, setSelectedOrder] = useState<string | null>(null);
  const [armyId, setArmyId] = useState('');
  const dispatchPanel = useRef<HTMLElement>(null);
  const query = useQuery({ queryKey: ['game', identity.email, 'market', city.world.id, resource, bookPage, ownPage, orderPage],
    queryFn: () => api.market(city.world.id, resource, bookPage, ownPage, orderPage), refetchInterval: 3000, retry: false });
  const data = query.data;
  const selected = data?.orders.find(row => row.id === selectedOrder && row.is_seller && row.phase === 'awaiting_dispatch');
  const military = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), enabled: !!selected, refetchInterval: selected ? 5000 : false, retry: false });
  const armies = military.data?.armies.filter(army => army.kind === 'field' && army.status === 'stationed'
    && army.units.some(stack => stack.count > 0)) || [];
  const army = armies.find(item => item.id === armyId);
  const quote = useQuery({ queryKey: ['game', identity.email, 'market-quote', city.world.id, selected?.id, army?.id],
    queryFn: () => api.tradeQuote(city.world.id, selected!.id, army!.id),
    // Command success invalidates game queries before clearing the selected contract.
    // A dispatched order no longer has a valid quote during that refresh.
    enabled: !!selected && !!army && !!data?.operating && !data.catching_up && !command.busy,
    refetchInterval: 10000, retry: false });
  useEffect(() => { if (selectedOrder && data && !selected) setSelectedOrder(null); }, [selectedOrder, data, selected]);
  useEffect(() => { if (selected) {dispatchPanel.current?.focus();dispatchPanel.current?.scrollIntoView({ block: 'start' });} }, [selected?.id]);
  const blocked = command.busy || stale || city.catching_up || query.isError || !data || data.catching_up;
  const format = (value: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(value / 1000);
  const run = (path: string, body: object, done?: () => void) => {
    if (data) command.run(`/worlds/${city.world.id}/market/${path}`, { ...body, expected_revision: data.clock.revision }, done);
  };
  return <section className="market-screen" aria-labelledby="market-title">
    <p className="eyebrow">{city.name} · {city.world.name}</p><h1 id="market-title">{t('marketUI.title')}</h1>
    <p>{t('marketUI.explanation')}</p><p className="notice">{t('marketUI.locationDisclosure')}</p>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {data && <>
      <nav className="market-sections" aria-label={t('marketUI.sections')}><a href="#market-book">{t('marketUI.book')}</a><a href="#market-own-offers">{t('marketUI.ownOffers')}</a><a href="#market-orders">{t('marketUI.orders')}</a></nav>
      {data.catching_up && <p role="status" className="notice">{t('catchingUp')}</p>}
      <section className="panel market-summary"><h2>{t('buildings.' + data.rules.facility)}</h2>
        <p>{t('marketUI.facility', { level: data.facility_level })} · {t(data.operating ? 'marketUI.operating' : 'marketUI.notOperating')}</p>
        {!data.operating && <div className="notice"><p>{t('marketUI.facilityHelp')}</p><button className="secondary" onClick={onCity}>{t('marketUI.openCity')}</button></div>}
        <p>{t('marketUI.slots', { used: data.offers_used, limit: data.offer_limit })} · {t('marketUI.contractSlots', { used: data.orders_used, limit: data.order_limit })}</p>
        <p>{t('marketUI.storage', { used: format(data.reserved_goods_milli), limit: format(data.goods_capacity_milli) })}</p>
        <p>{t('marketUI.limitsExplanation')}</p>
      </section>
      <NewOffer data={data} blocked={blocked} format={format} submit={(body, done) => run('offers', body, done)}/>
      <label>{t('marketUI.filter')}<select value={resource} onChange={event => {setResource(event.target.value);setBookPage(0);setOwnPage(0);}}>
        <option value="">{t('marketUI.allResources')}</option>
        {resources.map(id => <option key={id} value={id}>{t(`resourcesNames.${id}`)}</option>)}
      </select></label>
      <section id="market-book" className="market-book"><h2>{t('marketUI.book')}</h2>
        {!data.offers.length && <p className="notice">{t('marketUI.emptyBook')}</p>}
        <div className="market-grid">{data.offers.map(row => <BuyOffer key={row.id} row={row} data={data} blocked={blocked}
          format={format} submit={quantity => run('buy', { offer_id: row.id, quantity_milli: quantity })}/>)}</div>
        <Pagination offset={bookPage} count={data.offers.length} size={25} onChange={setBookPage}/>
      </section>
      <section id="market-own-offers" className="market-owned"><h2>{t('marketUI.ownOffers')}</h2><p>{t('marketUI.closeExplanation')}</p>
        {!data.own_offers.length && <p>{t('marketUI.emptyOwn')}</p>}
        <div className="market-grid">{data.own_offers.map(row => <article className="panel market-card" key={row.id} data-offer-id={row.id}>
          <h3>{t(`resourcesNames.${row.resource}`)}</h3><p>{t(row.is_open ? 'marketUI.listed' : 'marketUI.closed')}</p>
          <p>{t('marketUI.available', { quantity: format(row.available_milli) })} · {t('marketUI.unitPrice', { price: format(row.unit_price_milli) })}</p>
          <p>{t('marketUI.allocated', { quantity: format(row.allocated_milli) })}</p>
          {row.is_open ? <button className="secondary" disabled={blocked} onClick={() => run('offers/close', { offer_id: row.id })}>{t('marketUI.close')}</button>
            : <><p>{t('marketUI.withdrawable', { quantity: format(row.withdrawable_milli || 0) })}</p>
              <button className="secondary" disabled={blocked || (row.withdrawable_milli ?? 0) <= 0} onClick={() => run('offers/withdraw', { offer_id: row.id })}>{t('marketUI.withdraw')}</button></>}
        </article>)}</div>
        <Pagination offset={ownPage} count={data.own_offers.length} size={25} onChange={setOwnPage}/>
      </section>
      <section id="market-orders" className="market-orders"><h2>{t('marketUI.orders')}</h2><p>{t('marketUI.claimExplanation')}</p>
        {!data.orders.length && <p>{t('marketUI.emptyOrders')}</p>}
        <div className="market-grid">{data.orders.map(row => <article className="panel market-contract" key={row.id} data-order-id={row.id}>
          <h3>{row.is_seller ? row.buyer_city_name : row.seller_city_name} · {t(`resourcesNames.${row.resource}`)}</h3>
          <p>{t(row.is_seller ? 'marketUI.sale' : 'marketUI.purchase')} · {t(`marketPhases.${row.phase}`)}</p>
          <dl className="cost-list"><div><dt>{t('marketUI.quantity')}</dt><dd>{format(row.quantity_milli)}</dd></div>
            <div><dt>{t('marketUI.orderPayment')}</dt><dd>{format(row.payment_milli)}</dd></div>
            <div><dt>{t('marketUI.delivered')}</dt><dd>{format(row.delivered_milli)}</dd></div>
            {['settled', 'cancelled'].includes(row.phase) && <>
              <div><dt>{t('marketUI.sellerPayment')}</dt><dd>{format(row.seller_credits_milli)}</dd></div>
              <div><dt>{t('marketUI.buyerRefund')}</dt><dd>{format(row.buyer_refund_milli)}</dd></div></>}
            <div><dt>{t('marketUI.claimable')}</dt><dd>{format(row.claimable_milli)}</dd></div></dl>
          {row.estimated_arrival_us != null && <p>{t('marketUI.eta', { duration: duration((row.estimated_arrival_us - data.clock.game_us) / data.clock.speed) })}</p>}
          {row.rail_blocked && <p role="status" className="notice">{t('missionUI.railWaiting')}</p>}
          {row.settled_us != null && <p>{t('marketUI.settledAt', { time: gameDate(row.settled_us, i18n.language) })}</p>}
          {row.mission_outcome && <p>{t(`expeditionOutcomes.${row.mission_outcome}`)}</p>}
          {row.phase === 'awaiting_dispatch' && <div className="market-actions">
            <button className="secondary" disabled={blocked} onClick={() => run('orders/cancel', { order_id: row.id })}>{t('marketUI.cancelOrder')}</button>
            {row.is_seller && <button disabled={blocked || !data.operating} onClick={() => {setSelectedOrder(row.id);setArmyId('');}}>{t('marketUI.prepareConvoy')}</button>}
          </div>}
          {['settled', 'cancelled'].includes(row.phase) && <button disabled={blocked || row.claimable_milli <= 0 || data.claim_room_milli <= 0}
            onClick={() => run('orders/claim', { order_id: row.id })}>{t('marketUI.collect')}</button>}
          {row.claimable_milli > 0 && data.claim_room_milli === 0 && <p className="shortage">{t('marketUI.creditFull')}</p>}
        </article>)}</div>
        <Pagination offset={orderPage} count={data.orders.length} size={25} onChange={setOrderPage}/>
      </section>
      {selected && <section ref={dispatchPanel} tabIndex={-1} className="panel market-dispatch" aria-label={t('marketUI.convoy')}>
        <h2>{t('marketUI.convoy')} · {selected.buyer_city_name}</h2><p>{t('marketUI.risk')}</p>
        <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
        {military.isPending && <p role="status">{t('waiting')}</p>}
        {!military.isPending && !armies.length && <p className="notice">{t('marketUI.noArmy')}</p>}
        <button className="secondary" onClick={onMilitary}>{t('marketUI.openMilitary')}</button>
        <label>{t('marketUI.army')}<select value={army?.id || ''} onChange={event => setArmyId(event.target.value)}>
          <option value="">{t('marketUI.chooseArmy')}</option>{armies.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        {army && quote.isPending && <p role="status">{t('waiting')}</p>}
        <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
        {army && quote.data && <><p>{t('marketUI.convoyCargo', { quantity: format(quote.data.quantity_milli), capacity: format(quote.data.cargo_milli) })}</p>
          <p>{t('marketUI.travel', { outward: duration(quote.data.outward_us / data.clock.speed), total: duration(quote.data.duration_us / data.clock.speed) })}</p>
          <dl className="cost-list">{Object.entries(quote.data.cost).map(([id, amount]) => <div key={id}><dt>{t(`resourcesNames.${id}`)}</dt><dd>{format(amount)}</dd></div>)}</dl>
          <TravelEffects effects={quote.data.modifiers}/>
          <button disabled={blocked || !data.operating || military.isError || military.data?.catching_up || quote.isError || quote.isFetching}
            onClick={() => {if (window.confirm(t('marketUI.dispatchConfirm'))) run('dispatch', { order_id: selected.id, army_id: army.id }, () => setSelectedOrder(null));}}>{t('marketUI.dispatch')}</button>
        </>}
      </section>}
    </>}
  </section>;
}

function NewOffer({ data, blocked, format, submit }: { data: State; blocked: boolean; format: (n: number) => string;
  submit: (body: object, done: () => void) => void }) {
  const { t } = useTranslation();
  const [resource, setResource] = useState<string>('coal');
  const [quantityText, setQuantity] = useState('10');
  const [priceText, setPrice] = useState('1');
  const quantity = parseTradeQuantity(quantityText), price = parseTradeQuantity(priceText);
  const valid = quantity !== null && price !== null && quantity <= data.balances[resource]
    && data.offers_used < data.offer_limit && data.reserved_goods_milli + quantity <= data.goods_capacity_milli;
  return <section className="panel"><h2>{t('marketUI.publish')}</h2>
    <form className="market-new-offer" onSubmit={event => {event.preventDefault();if (valid && !blocked && data.operating)
      submit({ resource, quantity_milli: quantity, unit_price_milli: price }, () => setQuantity(''));}}>
      <label>{t('marketUI.resource')}<select value={resource} onChange={event => setResource(event.target.value)}>{resources.map(id => <option key={id} value={id}>{t(`resourcesNames.${id}`)}</option>)}</select></label>
      <p>{t('marketUI.freeStock', { quantity: format(data.balances[resource]) })}</p>
      <label>{t('marketUI.quantity')}<input inputMode="decimal" value={quantityText} onChange={event => setQuantity(event.target.value)} required aria-invalid={quantityText !== '' && quantity === null}/></label>
      <label>{t('marketUI.priceInput')}<input inputMode="decimal" value={priceText} onChange={event => setPrice(event.target.value)} required aria-invalid={priceText !== '' && price === null}/></label>
      <p>{t('marketUI.precision', { maximum: format(MAX_TRADE_MILLI) })}</p>
      <button disabled={blocked || !data.operating || !valid}>{t('marketUI.publish')}</button>
    </form>
  </section>;
}

function BuyOffer({ row, data, blocked, format, submit }: { row: Offer; data: State; blocked: boolean;
  format: (n: number) => string; submit: (quantity: number) => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState(() => String(Math.min(1000, row.available_milli) / 1000));
  const quantity = parseTradeQuantity(text), payment = quotePayment(quantity, row.unit_price_milli);
  const own = row.seller_city_id === data.city_id;
  const valid = !own && quantity !== null && payment !== null && quantity <= row.available_milli
    && payment <= data.balances.credits && data.orders_used < data.order_limit;
  return <article className="panel market-book-card market-card" data-offer-id={row.id}>
    <h3>{t(`resourcesNames.${row.resource}`)} · {row.seller_city_name}</h3>
    <p>{t(`factions.${row.seller_faction}`)} · {row.x}, {row.y}</p>
    <p>{t('marketUI.available', { quantity: format(row.available_milli) })} · {t('marketUI.unitPrice', { price: format(row.unit_price_milli) })}</p>
    {own ? <p>{t('marketUI.yourOffer')}</p> : <form onSubmit={event => {event.preventDefault();if (valid && !blocked && data.operating
      && window.confirm(t('marketUI.buyConfirm', { quantity: format(quantity!), resource: t(`resourcesNames.${row.resource}`), payment: format(payment!) }))) submit(quantity!);}}>
      <label>{t('marketUI.quantity')}<input inputMode="decimal" value={text} onChange={event => setText(event.target.value)} required aria-invalid={text !== '' && quantity === null}/></label>
      {payment !== null ? <p>{t('marketUI.reservePayment', { payment: format(payment) })}</p> : <p>{t('marketUI.precision', { maximum: format(MAX_TRADE_MILLI) })}</p>}
      <button disabled={blocked || !data.operating || !valid}>{t('marketUI.buy')}</button>
    </form>}
  </article>;
}
