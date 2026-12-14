import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { ErrorNotice, Pagination } from './common';
import type { GameCommand } from './useCommand';
import { AllianceIntel } from './AllianceIntel';
import { AllianceRail } from './AllianceRail';
import { Treasury } from './Treasury';

type Change = components['schemas']['ChangeAlliance'];
type Offer = components['schemas']['InvitationView'];

export function Alliances({ city, identity, command, blocked, contact }: {
  city: City; identity: Identity; command: GameCommand; blocked: boolean;
  contact?: components['schemas']['Contact'];
}) {
  const { t } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [name, setName] = useState('');
  const wid = city.world.id;
  const path = `/worlds/${wid}/alliances`;
  const view = useQuery({ queryKey: ['game', identity.email, 'alliance', wid, offset],
    queryFn: () => api.alliance(wid, offset), refetchInterval: 10000, retry: false });
  const data = view.isError ? undefined : view.data;
  const roster = data?.roster;
  const role = roster?.members.find(m => m.city_id === city.id)?.role;
  const disabled = blocked || command.busy || view.isFetching || !data;
  const full = roster && roster.members.length >= data!.maximum_members;
  const eligible = contact && !roster?.members.some(m => m.city_id === contact.city_id)
    && !roster?.outgoing.some(i => i.other_city_id === contact.city_id);

  function act(action: Change['action'], label: string, target?: string, offer?: Offer) {
    if (disabled || (!roster && !offer)) return;
    const prompt = t('allianceUI.confirm', { action: t(`allianceUI.${action}`), name: label });
    if (!window.confirm(prompt)) return;
    command.run(path + '/actions', {
      action, alliance_id: offer?.alliance_id ?? roster!.alliance_id,
      expected_alliance_revision: offer?.alliance_revision ?? roster!.revision,
      ...(target && { target_id: target }), ...(offer && { invitation_id: offer.invitation_id }),
    } satisfies Change, () => setOffset(0));
  }

  return <section className="panel" aria-label={t('allianceUI.title')}>
    <h2>{t('allianceUI.title')}</h2>
    <ErrorNotice error={view.error} retry={() => void view.refetch()}/>
    {view.isPending && <p role="status">{t('waiting')}</p>}
    {data && <p>{t('allianceUI.rules', { limit: data.maximum_members })}</p>}
    {data && !roster && <>
      <form onSubmit={event => {
        event.preventDefault();
        if (disabled || name.trim().length < 3) return;
        if (window.confirm(t('allianceUI.confirm', { action: t('allianceUI.create'), name: name.trim() })))
          command.run(path, { name: name.trim() }, () => { setName(''); setOffset(0); });
      }}>
        <label>{t('allianceUI.name')}<input required minLength={3} maxLength={48} value={name}
          disabled={command.busy} onChange={event => setName(event.target.value)}/></label>
        <button disabled={disabled || name.trim().length < 3}>{t('allianceUI.create')}</button>
      </form>
      <h3>{t('allianceUI.incoming')}</h3>
      <p>{t('allianceUI.closeOthers')}</p>
      {!data.incoming.length && <p>{t('allianceUI.empty')}</p>}
      {data.incoming.map(i => <article className="rail-card" key={i.invitation_id}>
        <strong>{i.alliance_name} · {i.other_city_name}</strong>
        <div className="action-buttons">{(['accept', 'decline'] as const).map(action =>
          <button key={action} disabled={disabled} onClick={() => act(action, i.alliance_name, undefined, i)}>
            {t(`allianceUI.${action}`)}</button>)}</div>
      </article>)}
      <Pagination offset={offset} count={data.incoming.length} size={25} onChange={setOffset}/>
    </>}
    {roster && <>
      <h3>{roster.name} · {roster.members.length}/{data?.maximum_members}</h3>
      {(role === 'leader' || role === 'officer') && <>
        {full ? <p>{t('allianceUI.full')}</p> : contact && eligible
          ? <button disabled={disabled} onClick={() => act('invite', contact.name, contact.city_id)}>
            {t('allianceUI.invite')} · {contact.name}</button> : <p>{t('allianceUI.select')}</p>}
        {!!roster.outgoing.length && <h3>{t('allianceUI.outgoing')}</h3>}
        {roster.outgoing.map(i => <article className="rail-card" key={i.invitation_id}>
          <strong>{i.other_city_name}</strong>
          <button className="secondary" disabled={disabled}
            onClick={() => act('withdraw', i.other_city_name, undefined, i)}>{t('allianceUI.withdraw')}</button>
        </article>)}
      </>}
      {roster.members.map(m => <article className="rail-card" key={m.city_id}>
        <strong>{m.city_name} · {t(`allianceUI.${m.role}`)}</strong>
        {role === 'leader' && m.city_id !== city.id && <div className="action-buttons">
          {([m.role === 'officer' ? 'demote' : 'promote', 'transfer', 'remove'] as const).map(action =>
            <button key={action} className="secondary" disabled={disabled}
              onClick={() => act(action, m.city_name, m.city_id)}>{t(`allianceUI.${action}`)}</button>)}
        </div>}
      </article>)}
      <Treasury key={roster.alliance_id + ':' + roster.revision} roster={roster} city={city}
        identity={identity} command={command} disabled={disabled}/>
      <AllianceRail key={'rail-' + roster.alliance_id + ':' + roster.revision}
        roster={roster} city={city} command={command} disabled={disabled}/>
      <AllianceIntel key={roster.alliance_id} roster={roster} city={city} command={command} disabled={disabled}/>
      {role === 'leader' && roster.members.length > 1 ? <p>{t('allianceUI.successor')}</p> :
        <button className="secondary" disabled={disabled || !role}
          onClick={() => act(role === 'leader' ? 'disband' : 'leave', roster.name)}>
          {t(role === 'leader' ? 'allianceUI.disband' : 'allianceUI.leave')}</button>}
    </>}
  </section>;
}
