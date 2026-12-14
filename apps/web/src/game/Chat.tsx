import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { ErrorNotice, Pagination } from './common';
import type { GameCommand } from './useCommand';
import { useChatLive } from './useChatLive';

type Send = components['schemas']['Send'];
type Channel = Send['channel'];
type Peer = { id: string; name: string };
type Props = { city: City; identity: Identity; command: GameCommand };

export function Chat({ city, identity, command }: Props) {
  const { t, i18n } = useTranslation();
  const wid = city.world.id;
  const path = `/worlds/${wid}/chat`;
  const [channel, setChannel] = useState<Channel>('global');
  const [peer, setPeer] = useState<Peer>();
  const [offset, setOffset] = useState(0);
  const [pages, setPages] = useState<string[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [report, setReport] = useState('');
  const [category, setCategory] = useState<components['schemas']['Report']['category']>('spam');
  const alliance = useQuery({ queryKey: ['game', identity.email, 'alliance', wid, 0],
    queryFn: () => api.alliance(wid, 0), refetchInterval: 10000, retry: false });
  const roster = alliance.isError ? null : alliance.data?.roster;
  const contacts = useQuery({ queryKey: ['game', identity.email, 'rail-contacts', wid, offset],
    queryFn: () => api.railContacts(wid, offset), enabled: channel === 'private', retry: false });
  const filters = useQuery({ queryKey: ['game', identity.email, 'chat-filters', wid],
    queryFn: () => api.chatFilters(wid), refetchInterval: 15000, retry: false, gcTime: 0 });
  const before = pages.at(-1);
  const active = channel !== 'alliance' || !!roster;
  useChatLive(identity.email, wid, channel, active);
  const aid = channel === 'alliance' ? roster?.alliance_id : undefined;
  const history = useQuery({ queryKey: ['game', identity.email, 'chat', wid, channel, aid, before],
    queryFn: () => api.chat(wid, channel, before), enabled: active, retry: false, gcTime: 0,
    refetchInterval: before ? 15000 : 4000 });
  const rows = active && !history.isError ? history.data : undefined;
  const options = new Map<string, string>();
  if (peer) options.set(peer.id, peer.name);
  if (!contacts.isError) contacts.data?.forEach(c => options.set(c.city_id, c.name));
  roster?.members.forEach(m => options.set(m.city_id, m.city_name));
  rows?.forEach(m => {
    options.set(m.sender_id, m.sender_name);
    if (m.recipient_id && m.recipient_name) options.set(m.recipient_id, m.recipient_name);
  });
  options.delete(city.id);
  const recipient = channel === 'private' ? peer?.id : undefined;
  const address = channel + ':' + (recipient || aid || '');
  const draft = drafts[address] || '';
  const locked = command.busy || !rows || (channel === 'private' && !recipient);
  function open(next: Channel, to?: Peer) {
    setChannel(next);
    setPeer(to);
    setPages([]);
    setReport('');
  }
  function filter(other_id: string, mode: 'mute' | 'block' | 'clear') {
    command.run(path + '/filters', { other_id, mode }, () => setPages([]));
  }
  return <section className="chat-screen">
    <p className="eyebrow">{city.world.name} · {city.name}</p>
    <h1>{t('chat.title')}</h1>
    <div className="action-buttons">{(['global', 'regional', 'alliance', 'private'] as const).map(ch =>
      <button key={ch} className={ch === channel ? '' : 'secondary'} aria-pressed={ch === channel}
        onClick={() => open(ch)}>{t(`chat.${ch}`)}</button>)}</div>
    <section className="panel">
      <h2>{t(`chat.${channel}`)}{aid && ' · ' + roster?.name}</h2>
      <p>{t('chat.retention')}</p>
      <ErrorNotice error={alliance.error} retry={() => void alliance.refetch()}/>
      {!active && !alliance.isPending && <p>{t('chat.membersOnly')}</p>}
      {channel === 'private' && <>
        <p>{t('chat.inbox')}</p>
        <ErrorNotice error={contacts.error} retry={() => void contacts.refetch()}/>
        <label>{t('chat.recipient')}<select value={recipient || ''} disabled={command.busy}
          onChange={e => open('private', e.target.value ? { id: e.target.value, name: options.get(e.target.value)! } : undefined)}>
          <option value="">{t('chat.choose')}</option>
          {[...options].map(([id, name]) => <option key={id} value={id}>{name} · {id.slice(0, 8)}</option>)}
        </select></label>
        {contacts.data && (offset > 0 || contacts.data.length === 25) &&
          <Pagination offset={offset} count={contacts.data.length} size={25} onChange={setOffset}/>}
      </>}
      {active && <form onSubmit={event => {
        event.preventDefault();
        if (locked || !draft.trim()) return;
        command.run(path, { channel, body: draft.trim(), recipient_id: recipient, alliance_id: aid } satisfies Send,
          () => { setDrafts(old => ({ ...old, [address]: '' })); setPages([]); });
      }}>
        <label>{t('chat.message')}<input value={draft} required maxLength={500} disabled={locked}
          onChange={e => setDrafts({ ...drafts, [address]: e.target.value })}/></label>
        <button disabled={locked || !draft.trim()}>{t('chat.send')}</button>
      </form>}
      {active && <ErrorNotice error={history.error} retry={() => void history.refetch()}/>}
      {active && history.isPending && <p role="status">{t('waiting')}</p>}
      {rows?.length === 0 && <p>{t('chat.empty')}</p>}
      {rows?.map(m => <article className="chat-entry" key={m.id}>
        <div className="section-heading"><strong><bdi>{m.sender_name}</bdi>
          {m.recipient_name && <> → <bdi>{m.recipient_name}</bdi></>}</strong>
          <time dateTime={m.sent_at}>{new Date(m.sent_at).toLocaleString(i18n.language)}</time></div>
        <p dir="auto">{m.body}</p>
        {m.sender_id !== city.id && <details>
          <summary>{t('chat.actions')}</summary>
          <div className="action-buttons">
            <button className="secondary" onClick={() => open('private', { id: m.sender_id, name: m.sender_name })}>{t('chat.reply')}</button>
            <button disabled={command.busy} className="secondary" onClick={() => filter(m.sender_id, 'mute')}>{t('chat.mute')}</button>
            <button disabled={command.busy} className="secondary" onClick={() => filter(m.sender_id, 'block')}>{t('chat.block')}</button>
            <button className="secondary" onClick={() => { setReport(m.id); setCategory('spam'); }}>{t('chat.report')}</button>
          </div>
          {report === m.id && <form onSubmit={event => {
            event.preventDefault();
            command.run(path + '/reports', { message_id: m.id, category }, () => setReport(''));
          }}>
            <label>{t('chat.category')}<select value={category} onChange={e => setCategory(e.target.value as typeof category)}>
              {(['spam','abuse','other'] as const).map(c => <option key={c} value={c}>{t(`chat.${c}`)}</option>)}
            </select></label>
            <button disabled={command.busy}>{t('chat.submit')}</button>
          </form>}
        </details>}
      </article>)}
      <div className="pagination">
        {before && <button className="secondary" onClick={() => setPages(pages.slice(0, -1))}>{t('chat.newer')}</button>}
        {rows?.length === 25 && <button className="secondary" onClick={() => setPages([...pages, rows[24].id])}>{t('chat.older')}</button>}
      </div>
    </section>
    <section className="panel"><h2>{t('chat.filters')}</h2><p>{t('chat.filterHelp')}</p>
      <ErrorNotice error={filters.error} retry={() => void filters.refetch()}/>
      {!filters.isError && filters.data?.map(f => <div className="section-heading" key={f.other_id}>
        <span>{f.name} · {t(`chat.${f.mode}`)}</span>
        <button className="secondary" disabled={command.busy} onClick={() => filter(f.other_id, 'clear')}>{t('chat.clear')}</button>
      </div>)}
    </section>
  </section>;
}
