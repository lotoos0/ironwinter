import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';
import { ReinforcementDispatch } from './ReinforcementDispatch';

type Props = { city: City; identity: Identity; command: GameCommand; blocked: boolean };
const options = { refetchInterval: 10000, retry: false } as const;

export function Reinforcements({ city, identity, command, blocked }: Props) {
  const { t, i18n } = useTranslation();
  const [contactPage, setContactPage] = useState(0);
  const [permissionPage, setPermissionPage] = useState(0);
  const [provider, setProvider] = useState('');
  const wid = city.world.id;
  const contacts = useQuery({ queryKey: ['game', identity.email, 'rail-contacts', wid, contactPage],
    queryFn: () => api.railContacts(wid, contactPage), ...options });
  const issued = useQuery({ queryKey: ['game', identity.email, 'reinforcement-permissions', wid, 'outgoing', permissionPage],
    queryFn: () => api.reinforcementPermissions(wid, 'outgoing', permissionPage), ...options });
  const choices = new Map<string, string>();
  contacts.data?.forEach(row => choices.set(row.city_id, row.name));
  issued.data?.forEach(row => choices.set(row.other_city_id, row.other_city_name));
  const locked = blocked || command.busy || city.catching_up;
  function consent(id: string, name: string, allowed: boolean) {
    if (window.confirm(t(allowed ? 'reinforcementControls.grantConfirm' : 'reinforcementControls.revokeConfirm', { name })))
      command.run(`/worlds/${wid}/reinforcements/permissions`, {
        provider_city_id: id, allowed, expected_revision: city.clock.revision,
      } satisfies components['schemas']['SetReinforcementPermission']);
  }
  return <section className="reinforcements" aria-label={t('reinforcementControls.title')}>
    <h2>{t('reinforcementControls.title')}</h2><p>{t('reinforcementControls.explanation')}</p>
    <section className="panel" aria-label={t('reinforcementControls.consent')}>
      <h3>{t('reinforcementControls.consent')}</h3>
      <p>{t('reinforcementControls.consentHelp')}</p>
      <p>{t('reinforcementControls.grantLimit', { count: city.reinforcement_rules?.maximum_active_grants })}</p>
      <ErrorNotice error={contacts.error} retry={() => void contacts.refetch()}/>
      <ErrorNotice error={issued.error} retry={() => void issued.refetch()}/>
      {(contacts.isPending || issued.isPending) && <p role="status">{t('waiting')}</p>}
      <label>{t('reinforcementControls.provider')}<select value={choices.has(provider) ? provider : ''}
        disabled={locked} onChange={event => setProvider(event.target.value)}>
        <option value="">{t('reinforcementControls.chooseCity')}</option>
        {[...choices].map(([id, name]) => <option value={id} key={id}>{name}</option>)}
      </select></label>
      <button disabled={locked || !choices.has(provider) || contacts.isError || contacts.isFetching || issued.isError || issued.isFetching}
        onClick={() => consent(provider, choices.get(provider)!, true)}>{t('reinforcementControls.grant')}</button>
      <Pagination offset={contactPage} count={contacts.data?.length || 0} size={25} onChange={setContactPage}/>
      {issued.data?.length === 0 && <p>{t('reinforcementControls.noPermissions')}</p>}
      {issued.data?.map(row => <article key={row.id} className="panel">
        <h4>{row.other_city_name}</h4><p>{t(row.allowed ? 'reinforcementControls.allowed' : 'reinforcementControls.revoked')}</p>
        <p>{t('reinforcementControls.issued', { time: gameDate(row.issued_us, i18n.language) })}</p>
        {row.allowed && <button className="secondary" disabled={locked || issued.isError || issued.isFetching}
          onClick={() => consent(row.other_city_id, row.other_city_name, false)}>{t('reinforcementControls.revoke')}</button>}
      </article>)}
      <Pagination offset={permissionPage} count={issued.data?.length || 0} size={25} onChange={setPermissionPage}/>
    </section>
    <ReinforcementDispatch city={city} identity={identity} command={command} blocked={locked}/>
    <DeploymentHistory city={city} identity={identity} command={command} blocked={locked} direction="incoming"/>
    <DeploymentHistory city={city} identity={identity} command={command} blocked={locked} direction="outgoing"/>
  </section>;
}

function DeploymentHistory({ city, identity, command, blocked, direction }: Props & { direction: 'incoming' | 'outgoing' }) {
  const { t, i18n } = useTranslation();
  const [page, setPage] = useState(0);
  const incoming = direction === 'incoming';
  const orders = useQuery({ queryKey: ['game', identity.email, 'reinforcements', city.world.id, direction, page],
    queryFn: () => api.reinforcements(city.world.id, direction, page), ...options });
  const title = t(incoming ? 'reinforcementControls.incoming' : 'reinforcementControls.outgoing');
  return <section className="panel" aria-label={title}><h3>{title}</h3>
    <ErrorNotice error={orders.error} retry={() => void orders.refetch()}/>
    {orders.isPending && <p role="status">{t('waiting')}</p>}
    {orders.data?.length === 0 && <p>{t('reinforcementControls.noDeployments')}</p>}
    {orders.data?.map(row => <article className="panel" key={row.mission_id} data-reinforcement-id={row.mission_id}>
      <h4>{row.other_city_name}</h4><p>{t('reinforcementControls.designation', { id: row.mission_id.slice(0, 8) })}</p>
      <p>{t(`reinforcementPhases.${row.phase}`)}</p>
      <p>{t('reinforcementControls.period', { seconds: row.station_seconds })}</p>
      {row.arrived_us != null && <p>{t('reinforcementUI.arrived', { time: gameDate(row.arrived_us, i18n.language) })}</p>}
      {row.expires_us != null && <p>{t('reinforcementUI.deadline', { time: gameDate(row.expires_us, i18n.language) })}</p>}
      {row.closed_us != null && <p>{t('reinforcementUI.closed', { time: gameDate(row.closed_us, i18n.language) })} · {t(`reinforcementOutcomes.${row.outcome}`)}</p>}
      {row.dismissal_requested_us != null && <p>{t('reinforcementControls.dismissalRequested', { time: gameDate(row.dismissal_requested_us, i18n.language) })}</p>}
      {incoming && row.dismissible && <button className="secondary" disabled={blocked || orders.isError || orders.isFetching}
        onClick={() => { if (window.confirm(t('reinforcementControls.dismissConfirm', { name: row.other_city_name })))
          command.run(`/worlds/${city.world.id}/reinforcements/${row.mission_id}/dismiss`, { expected_revision: city.clock.revision });
        }}>{t('reinforcementControls.dismiss')}</button>}
    </article>)}
    <Pagination offset={page} count={orders.data?.length || 0} size={25} onChange={setPage}/>
  </section>;
}
