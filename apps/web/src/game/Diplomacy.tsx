import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';
import { CityAttacks } from './CityAttacks';
import { Interceptions } from './Interceptions';
import { Reinforcements } from './Reinforcements';
import { Escorts } from './Escorts';
import { Alliances } from './Alliances';

type PoliticalCommand = components['schemas']['RelationCommand'];
type Peaceful = NonNullable<PoliticalCommand['relation']>;
const peaceful: Peaceful[] = ['neutral', 'non_aggression', 'trade_agreement', 'allied'];

export function Diplomacy({ city, identity, command, stale, refreshing, onReport }: {
  city: City; identity: Identity; command: GameCommand; stale: boolean; refreshing: boolean;
  onReport: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const wid = city.world.id;
  const [contactPage, setContactPage] = useState(0);
  const [relationPage, setRelationPage] = useState(0);
  const [selected, setSelected] = useState('');
  const [desired, setDesired] = useState<Peaceful>('non_aggression');
  const options = { refetchInterval: 10000, retry: false } as const;
  const protection = useQuery({ queryKey: ['game', identity.email, 'protection', wid],
    queryFn: () => api.protection(wid), refetchInterval: 5000, retry: false });
  const contacts = useQuery({ queryKey: ['game', identity.email, 'rail-contacts', wid, contactPage],
    queryFn: () => api.railContacts(wid, contactPage), ...options });
  const relations = useQuery({ queryKey: ['game', identity.email, 'relations', wid, relationPage],
    queryFn: () => api.relations(wid, relationPage), ...options });
  const detail = useQuery({ queryKey: ['game', identity.email, 'relation', wid, selected],
    queryFn: () => api.relations(wid, 0, selected), enabled: !!selected, ...options });
  const current = selected ? detail.data?.[0] : undefined;
  const choices = new Map<string, string>();
  contacts.data?.forEach(c => choices.set(c.city_id, c.name));
  relations.data?.forEach(r => choices.set(r.other_city_id, r.other_city_name));
  if (current) choices.set(current.other_city_id, current.other_city_name);
  const terms = peaceful.filter(term => term !== current?.relation);
  const term = terms.find(term => term === desired) || terms[0];
  const p = current?.proposal;
  const authored = p?.proposer_city_id === city.id;
  const blocked = command.busy || stale || refreshing || city.catching_up || !current
    || detail.isError || detail.isFetching || protection.isError || protection.isFetching || !protection.data?.available;
  function run(action: PoliticalCommand['action'], extra: Pick<PoliticalCommand, 'proposal_id' | 'relation'> = {}) {
    if (blocked || !current) return;
    const message = action === 'declare_war' ? t('diplomacyUI.warConfirm', { name: current.other_city_name })
      : t('diplomacyUI.confirm', { action: t(`diplomacyActions.${action}`), name: current.other_city_name,
        terms: t(`diplomaticRelations.${action === 'terminate' ? current.relation : extra.relation || p?.relation || current.relation}`) });
    if (window.confirm(message)) command.run(`/worlds/${wid}/diplomacy/relations`, {
      other_city_id: current.other_city_id, action, expected_pair_revision: current.pair_revision,
      expected_revision: city.clock.revision, ...extra,
    } satisfies PoliticalCommand);
  }
  return <section className="diplomacy-screen"><p className="eyebrow">{city.world.name} · {city.name}</p>
    <h1>{t('diplomacyUI.title')}</h1><p>{t('diplomacyUI.explanation')}</p>
    <section className="panel" aria-label={t('diplomacyUI.protection')}><h2>{t('diplomacyUI.protection')}</h2>
      <ErrorNotice error={protection.error} retry={() => void protection.refetch()}/>
      {protection.isPending && <p role="status">{t('waiting')}</p>}
      {protection.data?.available && <>
        {protection.data.kind ? <p>{t(protection.data.kind === 'recovery' ? 'diplomacyUI.recoveryProtected' : 'diplomacyUI.protected', {
          remaining: duration(protection.data.remaining_real_us), time: gameDate(protection.data.until_us!, i18n.language) })}</p>
          : protection.data.forfeited_us != null ? <p className="notice">{t('diplomacyUI.forfeited', {
            time: gameDate(protection.data.forfeited_us, i18n.language) })}</p> : <p>{t('diplomacyUI.expired')}</p>}
        <p>{t('diplomacyUI.protectionHelp')}</p>
      </>}
    </section>
    <section className="panel" aria-label={t('diplomacyUI.selection')}><h2>{t('diplomacyUI.selection')}</h2>
      <p>{t('diplomacyUI.discovery')}</p>
      <ErrorNotice error={contacts.error} retry={() => void contacts.refetch()}/>
      {contacts.isPending && <p role="status">{t('waiting')}</p>}
      <label>{t('diplomacyUI.city')}<select value={selected} disabled={command.busy} onChange={e => setSelected(e.target.value)}>
        <option value="">{t('diplomacyUI.chooseCity')}</option>
        {[...choices].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      {!contacts.isPending && !choices.size && <p>{t('diplomacyUI.noContacts')}</p>}
      <Pagination offset={contactPage} count={contacts.data?.length || 0} size={25}
        onChange={page => { setContactPage(page); setSelected(''); }}/>
    </section>
    {city.alliance_available && <Alliances key={`${identity.email}:${wid}`} city={city} identity={identity}
      command={command} blocked={stale || refreshing || city.catching_up}
      contact={contacts.isError ? undefined : contacts.data?.find(c => c.city_id === selected)}/>}
    <section className="panel" aria-label={t('diplomacyUI.current')}><h2>{t('diplomacyUI.current')}</h2>
      <ErrorNotice error={relations.error} retry={() => void relations.refetch()}/>
      {relations.isPending && <p role="status">{t('waiting')}</p>}
      {relations.data?.length === 0 && <p>{t('diplomacyUI.noRelations')}</p>}
      {relations.data?.map(row => <article className="rail-card" key={row.other_city_id}>
        <h3>{row.other_city_name}</h3><p>{t(`diplomaticRelations.${row.relation}`)}</p>
        {row.proposal && <p>{t('diplomacyUI.pending', { terms: t(`diplomaticRelations.${row.proposal.relation}`) })}</p>}
        <button className="secondary" disabled={command.busy || relations.isError || relations.isFetching}
          onClick={() => setSelected(row.other_city_id)}>{t('diplomacyUI.inspect')}</button>
      </article>)}
      <Pagination offset={relationPage} count={relations.data?.length || 0} size={25}
        onChange={page => { setRelationPage(page); setSelected(''); }}/>
    </section>
    {selected && <section className="panel" aria-label={t('diplomacyUI.negotiation')}><h2>{t('diplomacyUI.negotiation')}</h2>
      <ErrorNotice error={detail.error} retry={() => void detail.refetch()}/>
      {detail.isPending && <p role="status">{t('waiting')}</p>}
      {current && <><h3>{current.other_city_name}</h3><p>{t(`diplomaticRelations.${current.relation}`)}</p>
        {p ? <><p>{t(authored ? 'diplomacyUI.yourProposal' : 'diplomacyUI.receivedProposal', {
          name: current.other_city_name, terms: t(`diplomaticRelations.${p.relation}`) })}</p>
          {authored ? <button disabled={blocked} onClick={() => run('withdraw', { proposal_id: p.id })}>{t('diplomacyActions.withdraw')}</button>
            : <div className="action-buttons"><button disabled={blocked} onClick={() => run('accept', { proposal_id: p.id })}>{t('diplomacyActions.accept')}</button>
              <button className="secondary" disabled={blocked} onClick={() => run('reject', { proposal_id: p.id })}>{t('diplomacyActions.reject')}</button></div>}
        </> : <><label>{t('diplomacyUI.terms')}<select value={term || ''} disabled={command.busy}
          onChange={e => setDesired(e.target.value as Peaceful)}>{terms.map(term => <option key={term} value={term}>{t(`diplomaticRelations.${term}`)}</option>)}</select></label>
          <button disabled={blocked || !term} onClick={() => run('propose', { relation: term })}>{t('diplomacyActions.propose')}</button>
        </>}
        <p>{t('diplomacyUI.consentHelp', { limit: city.diplomacy_rules?.maximum_pending_proposals })}</p>
        {['non_aggression', 'trade_agreement', 'allied'].includes(current.relation)
          && <button className="secondary" disabled={blocked} onClick={() => run('terminate')}>{t('diplomacyActions.terminate')}</button>}
        {['neutral', 'hostile', 'trade_agreement'].includes(current.relation) && <>
          <p className="notice">{t('diplomacyUI.warHelp')}</p>
          <button className="secondary" disabled={blocked} onClick={() => run('declare_war')}>{t('diplomacyActions.declare_war')}</button>
        </>}
      </>}
    </section>}
    {city.city_combat_available && <CityAttacks city={city} identity={identity} command={command} target={selected}
      blocked={stale || refreshing || protection.isError || protection.isFetching || !protection.data?.available
        || (!!selected && (detail.isError || detail.isFetching || !current))} onReport={onReport}/>}
    {city.interception_available && <Interceptions city={city} identity={identity} command={command}
      blocked={stale || refreshing || protection.isError || protection.isFetching || !protection.data?.available}
      onReport={onReport}/>}
    {city.escort_available && <Escorts key={`escort:${identity.email}:${wid}`} city={city} identity={identity}
      command={command} blocked={stale || refreshing || city.catching_up || command.busy}/>}
    {city.reinforcement_available && <Reinforcements key={`${identity.email}:${wid}`} city={city} identity={identity}
      command={command} blocked={stale || refreshing || city.catching_up}/>}
  </section>;
}
