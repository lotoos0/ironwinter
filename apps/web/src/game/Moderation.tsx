import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { ErrorNotice, Pagination } from './common';
import type { GameCommand } from './useCommand';

type Review = components['schemas']['Review'];

export function Moderation({ identity, command }: { identity: Identity; command: GameCommand }) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState('');
  const worlds = useQuery({ queryKey: ['game', identity.email, 'chat-worlds', offset],
    queryFn: () => api.chatWorlds(offset), retry: false, refetchInterval: 15000, gcTime: 0 });
  const world = !worlds.isError && worlds.data?.find(w => w.world_id === selected);
  const cases = useQuery({ queryKey: ['game', identity.email, 'chat-cases', selected],
    queryFn: () => api.chatCases(selected), enabled: !!world, retry: false, refetchInterval: 15000, gcTime: 0 });
  const messages = new Map<string, components['schemas']['Case']>();
  if (world && !cases.isError) cases.data?.forEach(item => messages.set(item.message_id, item));
  return <section className="panel chat-screen">
    <h2>{t('chat.review')}</h2>
    <ErrorNotice error={worlds.error} retry={() => void worlds.refetch()}/>
    {worlds.isPending && <p role="status">{t('waiting')}</p>}
    {!worlds.isError && worlds.data && <>
      {!worlds.data.length && <p>{t('chat.noReports')}</p>}
      {!!worlds.data.length && <label>{t('chat.reportWorld')}<select value={world ? selected : ''}
        disabled={command.busy} onChange={e => setSelected(e.target.value)}>
        <option value="">{t('chat.selectWorld')}</option>
        {worlds.data.map(w => <option key={w.world_id} value={w.world_id}>{w.name} · {w.world_id.slice(0,8)} ({w.pending})</option>)}
      </select></label>}
      {(offset > 0 || worlds.data.length === 25) && <Pagination offset={offset} count={worlds.data.length}
        size={25} onChange={n => { setSelected(''); setOffset(n); }}/>}
    </>}
    {world && <>
      <ErrorNotice error={cases.error} retry={() => void cases.refetch()}/>
      {cases.isPending && <p role="status">{t('waiting')}</p>}
      {Array.from(messages.values()).map(m => <article key={m.message_id} className="chat-entry">
        <strong>{m.sender_name} · {t(`chat.${m.channel}`)}</strong>
        <p>{new Date(m.sent_at).toLocaleString(i18n.language)} · {[...new Set(cases.data?.filter(c =>
          c.message_id === m.message_id).map(c => t(`chat.${c.category}`)))].join(', ')}</p>
        <blockquote dir="auto">{m.body}</blockquote>
        <form onSubmit={event => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          const decision = fields.get('decision') as Review['decision'];
          const reason = String(fields.get('reason')).trim();
          if (reason.length < 8 || !window.confirm(t('chat.confirm', {
            decision: t(`chat.${decision}`), sender: m.sender_name, world: world.name }))) return;
          command.run(`/worlds/${selected}/chat/moderation`, { message_id: m.message_id, decision, reason } satisfies Review);
        }}>
          <label>{t('chat.decision')}<select required name="decision" defaultValue="">
            <option value="" disabled>{t('chat.chooseDecision')}</option>
            {(['dismiss','hide','silence_24h'] as const).map(d => <option key={d} value={d}>{t(`chat.${d}`)}</option>)}
          </select></label>
          <label>{t('chat.reason')}<input name="reason" required minLength={8} maxLength={300}/></label>
          <button disabled={command.busy || cases.isFetching}>{t('chat.resolve')}</button>
        </form>
      </article>)}
    </>}
  </section>;
}
