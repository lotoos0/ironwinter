import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { duration, ErrorNotice, Pagination } from './common';
import type { GameCommand } from './useCommand';
import { TravelEffects } from './TravelEffects';

type Props = { city: City; identity: Identity; command: GameCommand; blocked: boolean };
const poll = { retry: false, refetchInterval: 10000 } as const;
const kinds = new Set(['market_delivery', 'field_supply', 'outpost_found', 'outpost_collect', 'outpost_supply', 'outpost_upgrade']);

export function Escorts(props: Props) {
  const { city, identity, command, blocked } = props;
  const { t } = useTranslation();
  const wid = city.world.id;
  const [page, setPage] = useState(0);
  const [contactsPage, setContactsPage] = useState(0);
  const [issuedPage, setIssuedPage] = useState(0);
  const [convoy, setConvoy] = useState('');
  const [provider, setProvider] = useState('');
  const missions = useQuery({ queryKey: ['game', identity.email, 'missions', wid, page],
    queryFn: () => api.missions(wid, page), ...poll });
  const contacts = useQuery({ queryKey: ['game', identity.email, 'rail-contacts', wid, contactsPage],
    queryFn: () => api.railContacts(wid, contactsPage), ...poll });
  const issued = useQuery({ queryKey: ['game', identity.email, 'escort-permissions', wid, 'outgoing', issuedPage],
    queryFn: () => api.escortPermissions(wid, 'outgoing', issuedPage), ...poll });
  const options = missions.data?.filter(m => kinds.has(m.kind) && m.status !== 'completed' && m.recall_requested_us == null) || [];
  const selected = options.find(m => m.id === convoy);
  const cities = new Map([[city.id, city.name]]);
  contacts.data?.forEach(c => cities.set(c.city_id, c.name));
  const locked = blocked || issued.isFetching || issued.isError;
  function consent(id: string, providerId: string, name: string, allowed: boolean) {
    if (window.confirm(t(allowed ? 'escortUI.allowConfirm' : 'escortUI.withdrawConfirm', { name, id: id.slice(0, 8) })))
      command.run(`/worlds/${wid}/escorts/permissions`, {
        convoy_mission_id: id, provider_city_id: providerId, allowed, expected_revision: city.clock.revision,
      } satisfies components['schemas']['SetEscortPermission']);
  }
  return <section aria-label={t('missionKinds.escort')}>
    <h2>{t('missionKinds.escort')}</h2>
    <section className="panel" aria-label={t('escortUI.consent')}>
      <h3>{t('escortUI.consent')}</h3><p>{t('escortUI.help')}</p>
      <ErrorNotice error={missions.error} retry={() => void missions.refetch()}/>
      <ErrorNotice error={contacts.error} retry={() => void contacts.refetch()}/>
      <ErrorNotice error={issued.error} retry={() => void issued.refetch()}/>
      {(missions.isPending || contacts.isPending || issued.isPending) && <p role="status">{t('waiting')}</p>}
      <label>{t('escortUI.own')}<select value={selected?.id || ''} disabled={blocked}
        onChange={e => setConvoy(e.target.value)}><option value="">{t('escortUI.choose')}</option>
        {options.map(m => <option key={m.id} value={m.id}>{m.army_name} · {t(`missionKinds.${m.kind}`)} · {m.id.slice(0, 8)}</option>)}
      </select></label>
      {missions.data && !options.length && <p>{t('escortUI.empty')}</p>}
      <Pagination offset={page} count={missions.data?.length || 0} size={25} onChange={setPage}/>
      <label>{t('escortUI.provider')}<select value={cities.has(provider) ? provider : ''} disabled={blocked}
        onChange={e => setProvider(e.target.value)}><option value="">{t('reinforcementControls.chooseCity')}</option>
        {[...cities].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <Pagination offset={contactsPage} count={contacts.data?.length || 0} size={25} onChange={setContactsPage}/>
      <button disabled={locked || !selected || selected.catching_up || !cities.has(provider) || contacts.isFetching ||
        contacts.isError || missions.isError || missions.isFetching ||
        issued.data?.some(r => r.convoy_mission_id === convoy && r.other_city_id === provider)}
        onClick={() => consent(convoy, provider, cities.get(provider)!, true)}>{t('escortUI.allow')}</button>
      <h4>{t('escortUI.issued')}</h4>
      {issued.data?.length === 0 && <p>{t('escortUI.noGrants')}</p>}
      {issued.data?.map(row => <article key={row.id}>
        <p>{row.other_city_name} · {row.convoy_mission_id.slice(0, 8)}</p>
        <button className="secondary" disabled={locked}
          onClick={() => consent(row.convoy_mission_id, row.other_city_id, row.other_city_name, false)}>{t('escortUI.withdraw')}</button>
      </article>)}
      <Pagination offset={issuedPage} count={issued.data?.length || 0} size={25} onChange={setIssuedPage}/>
    </section>
    <Dispatch {...props}/>
  </section>;
}

function Dispatch({ city, identity, command, blocked }: Props) {
  const { t, i18n } = useTranslation();
  const wid = city.world.id;
  const [page, setPage] = useState(0);
  const [grantId, setGrantId] = useState('');
  const [armyId, setArmyId] = useState('');
  const incoming = useQuery({ queryKey: ['game', identity.email, 'escort-permissions', wid, 'incoming', page],
    queryFn: () => api.escortPermissions(wid, 'incoming', page), ...poll });
  const military = useQuery({ queryKey: ['game', identity.email, 'military', wid],
    queryFn: () => api.military(wid), ...poll });
  const armies = military.data?.armies.filter(a => a.kind === 'field' && a.status === 'stationed'
    && a.units.some(unit => unit.count > 0)) || [];
  const army = armies.find(a => a.id === armyId);
  const grant = incoming.data?.find(row => row.id === grantId && row.allowed);
  const ready = !!army && !!grant && !command.busy && !city.catching_up && !military.data?.catching_up &&
    !incoming.isError && !military.isError;
  const quote = useQuery({ queryKey: ['game', identity.email, 'escort-quote', wid, army?.id, grant?.id],
    queryFn: () => api.escortQuote(wid, army!.id, grant!.convoy_mission_id, grant!.id),
    enabled: ready, ...poll, staleTime: 5000 });
  const preview = grant && army ? quote.data : undefined;
  const stale = !!preview && preview.world_revision < city.clock.revision;
  const affordable = preview && Object.entries(preview.cost).every(([r, n]) => (city.balances[r] || 0) >= n);
  const numbers = new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 });
  return <section className="panel" aria-label={t('escortUI.dispatch')}>
    <h3>{t('escortUI.dispatch')}</h3><p>{t('escortUI.risk')}</p>
    <ErrorNotice error={incoming.error} retry={() => void incoming.refetch()}/>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {(incoming.isPending || military.isPending) && <p role="status">{t('waiting')}</p>}
    {incoming.data?.length === 0 && <p>{t('escortUI.noGrants')}</p>}
    <label>{t('escortUI.received')}<select value={grant?.id || ''} onChange={e => setGrantId(e.target.value)} disabled={blocked}>
      <option value="">{t('escortUI.choose')}</option>
      {incoming.data?.map(row => <option key={row.id} value={row.id}>{row.other_city_name} · {row.convoy_mission_id.slice(0, 8)}</option>)}
    </select></label>
    <Pagination offset={page} count={incoming.data?.length || 0} size={25} onChange={setPage}/>
    {military.data && !armies.length && <p>{t('reinforcementControls.noArmy')}</p>}
    <label>{t('escortUI.army')}<select value={army?.id || ''} onChange={e => setArmyId(e.target.value)} disabled={blocked}>
      <option value="">{t('reinforcementControls.chooseArmy')}</option>
      {armies.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
    </select></label>
    {ready && quote.isPending && <p role="status">{t('waiting')}</p>}
    {ready && <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>}
    {preview && grant && army && <>
      <h4>{t('escortUI.rendezvous', preview.target)}</h4>
      <p>{t('escortUI.travel', { outward: duration(preview.outward_us / city.clock.speed),
        total: duration(preview.duration_us / city.clock.speed) })}</p>
      <h4>{t('reinforcementControls.reservation')}</h4>
      <dl className="cost-list">{Object.entries(preview.cost).map(([r, n]) => <div key={r}>
        <dt>{t(`resourcesNames.${r}`)}</dt><dd>{numbers.format(n / city.quantity_scale)}</dd>
      </div>)}</dl>
      <TravelEffects effects={preview.modifiers}/>
      {!affordable && <p className="shortage">{t('errors.insufficient_resources')}</p>}
      {stale && <p className="notice">{t('reinforcementControls.staleQuote')}</p>}
      <button disabled={blocked || !ready || incoming.isFetching || military.isFetching || quote.isFetching ||
        quote.isError || stale || !affordable} onClick={() => {
        if (window.confirm(t('escortUI.confirm', { army: army.name, id: grant.convoy_mission_id.slice(0, 8) })))
          command.run(`/worlds/${wid}/missions/escort`, {
            army_id: army.id, convoy_mission_id: grant.convoy_mission_id, expected_permission_id: grant.id,
            expected_revision: preview.world_revision, confirm_risk: true,
          } satisfies components['schemas']['EscortCommand'], () => setArmyId(''));
      }}>{t('escortUI.dispatch')}</button>
    </>}
  </section>;
}
