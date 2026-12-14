import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { ErrorNotice, gameDate } from './common';
import { parseQuantity } from './quantity';
import type { GameCommand } from './useCommand';

export function Treasury({ roster, city, identity, command, disabled }: {
  roster: components['schemas']['RosterView']; city: City; identity: Identity;
  command: GameCommand; disabled: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [pages, setPages] = useState<number[]>([]);
  const [text, setText] = useState('');
  const [recipient, setRecipient] = useState('');
  const before = pages.at(-1);
  const wid = city.world.id;
  const query = useQuery({
    queryKey: ['game', identity.email, 'treasury', wid, roster.alliance_id, roster.revision, before],
    queryFn: () => api.treasury(wid, before), retry: false, refetchInterval: 10000,
  });
  const data = !query.isError && query.data?.alliance_id === roster.alliance_id ? query.data : undefined;
  const owner = roster.members.find(m => m.city_id === city.id);
  const leader = owner?.role === 'leader';
  const target = roster.members.find(m => m.city_id === recipient);
  const amount = parseQuantity(text);
  const locked = disabled || query.isFetching || !amount || !data || !owner;
  const last = data?.history.at(-1);
  const format = (n: number) => Math.trunc(Math.abs(n) / 1000).toLocaleString(i18n.language)
    + (i18n.language.startsWith('pl') ? ',' : '.') + String(Math.abs(n) % 1000).padStart(3, '0');

  function submit(action: 'deposit' | 'payout') {
    const member = action === 'deposit' ? owner : target;
    if (locked || !member || !amount || !data || (action === 'payout' && (!leader || amount > data.balance_milli))) return;
    if (!window.confirm(t(`treasury.confirm_${action}`, { amount: format(amount), name: member.city_name }))) return;
    command.run(`/worlds/${wid}/alliances/treasury`, {
      action, alliance_id: roster.alliance_id, expected_alliance_revision: roster.revision,
      expected_treasury_revision: data.revision, city_id: member.city_id, amount_milli: amount,
    } satisfies components['schemas']['Transfer'], () => { setText(''); setRecipient(''); setPages([]); });
  }

  return <section className="rail-card" aria-label={t('treasury.title')}>
    <h3>{t('treasury.title')}</h3>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {data && <>
      <strong>{t('treasury.balance', { amount: format(data.balance_milli) })}</strong>
      <p>{t('treasury.rules')}</p>
      <label>{t('treasury.amount')}<input inputMode="decimal" value={text} disabled={command.busy}
        onChange={e => setText(e.target.value)} aria-invalid={!!text && !amount}/></label>
      {text && !amount && <p role="alert">{t('treasury.invalid')}</p>}
      <button disabled={locked} onClick={() => submit('deposit')}>{t('treasury.deposit')}</button>
      {leader && <>
        <label>{t('treasury.recipient')}<select value={recipient} disabled={command.busy}
          onChange={e => setRecipient(e.target.value)}>
          <option value="">{t('treasury.choose')}</option>
          {roster.members.map(m => <option key={m.city_id} value={m.city_id}>{m.city_name}</option>)}
        </select></label>
        <button disabled={locked || !target || !amount || amount > data.balance_milli}
          onClick={() => submit('payout')}>{t('treasury.payout')}</button>
      </>}
      <h4>{t('treasury.history')}</h4>
      {!data.history.length && <p>{t('treasury.empty')}</p>}
      {data.history.map(row => <article key={row.revision}>
        <strong>{t(row.delta_milli > 0 ? 'treasury.paidIn' : 'treasury.paidOut', {
          actor: row.actor_name, city: row.city_name, amount: format(row.delta_milli),
        })}</strong>
        <p>{gameDate(row.game_us, i18n.language)} · {t('treasury.balance', { amount: format(row.balance_milli) })}</p>
      </article>)}
    </>}
    {(before || data?.has_more) && <div className="pagination">
      <button className="secondary" disabled={!before || query.isFetching}
        onClick={() => setPages(pages.slice(0, -1))}>{t('previous')}</button>
      <button className="secondary" disabled={!data?.has_more || query.isFetching}
        onClick={() => last && setPages([...pages, last.revision])}>{t('next')}</button>
    </div>}
  </section>;
}
