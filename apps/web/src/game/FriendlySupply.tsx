import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import { ErrorNotice, gameDate, Pagination } from './common';
import { FieldSupply } from './FieldSupply';
import type { GameCommand } from './useCommand';

export function FriendlySupply({ city, identity, command, stale, refreshing }: {
  city: City; identity: Identity; command: GameCommand; stale: boolean; refreshing: boolean;
}) {
  const { t, i18n } = useTranslation();
  const wid = city.world.id;
  const [missionPage, setMissionPage] = useState(0);
  const [contactPage, setContactPage] = useState(0);
  const [permissionPage, setPermissionPage] = useState(0);
  const [recipientPage, setRecipientPage] = useState(0);
  const [direction, setDirection] = useState<'incoming' | 'outgoing'>('outgoing');
  const [missionId, setMissionId] = useState('');
  const [supplierId, setSupplierId] = useState('');
  const [recipientId, setRecipientId] = useState('');
  const [planning, setPlanning] = useState<string | null>(null);
  const options = { refetchInterval: 10000, retry: false } as const;
  const missions = useQuery({ queryKey: ['game', identity.email, 'missions', wid, missionPage],
    queryFn: () => api.missions(wid, missionPage), ...options });
  const contacts = useQuery({ queryKey: ['game', identity.email, 'rail-contacts', wid, contactPage],
    queryFn: () => api.railContacts(wid, contactPage), ...options });
  const permissions = useQuery({ queryKey: ['game', identity.email, 'supply-permissions', wid, direction, permissionPage],
    queryFn: () => api.supplyPermissions(wid, direction, permissionPage), ...options });
  const recipients = useQuery({ queryKey: ['game', identity.email, 'supply-recipients', wid, recipientPage],
    queryFn: () => api.supplyRecipients(wid, recipientPage), ...options });
  const available = missions.data?.filter(m => m.status !== 'completed' && m.kind !== 'field_supply'
    && m.recall_requested_us == null) || [];
  const mission = available.find(m => m.id === missionId);
  const supplier = contacts.data?.find(c => c.city_id === supplierId);
  const recipient = recipients.data?.find(r => r.recipient_id === recipientId);
  const target = recipients.data?.find(r => r.recipient_id === planning);
  const reference = (id: string) => t('friendlySupplyUI.reference', { reference: id.slice(0, 8) });
  const label = (name: string, id: string) => `${name} · ${reference(id)}`;
  const blocked = command.busy || stale || refreshing || city.catching_up;
  const grantBlocked = blocked || missions.isError || missions.isFetching || contacts.isError || contacts.isFetching
    || !mission || mission.catching_up || !supplier;
  const setPermission = (recipient: string, supplier: string, allowed: boolean) =>
    command.run(`/worlds/${wid}/supply/permissions`, { recipient_id: recipient,
      beneficiary_city_id: supplier, allowed, expected_revision: city.clock.revision });
  return <section className="panel friendly-supply" aria-label={t('friendlySupplyUI.title')}>
    <h2>{t('friendlySupplyUI.title')}</h2><p>{t('friendlySupplyUI.explanation')}</p>
    <p className="notice">{t('friendlySupplyUI.revokeHelp')}</p>
    <section aria-label={t('friendlySupplyUI.grantTitle')}><h3>{t('friendlySupplyUI.grantTitle')}</h3>
      <p>{t('friendlySupplyUI.discovery')}</p>
      <ErrorNotice error={missions.error} retry={() => void missions.refetch()}/>
      <ErrorNotice error={contacts.error} retry={() => void contacts.refetch()}/>
      {(missions.isPending || contacts.isPending) && <p role="status">{t('waiting')}</p>}
      <fieldset disabled={blocked || missions.isError || missions.isFetching || contacts.isError || contacts.isFetching}>
        <label>{t('friendlySupplyUI.mission')}<select value={mission?.id || ''} onChange={e => setMissionId(e.target.value)}>
          <option value="">{t('friendlySupplyUI.chooseMission')}</option>
          {available.map(m => <option key={m.id} value={m.id}>{label(m.army_name, m.id)}</option>)}
        </select></label>
        <label>{t('friendlySupplyUI.supplier')}<select value={supplier?.city_id || ''} onChange={e => setSupplierId(e.target.value)}>
          <option value="">{t('friendlySupplyUI.chooseSupplier')}</option>
          {contacts.data?.map(c => <option key={c.city_id} value={c.city_id}>{c.name}</option>)}
        </select></label>
        <button disabled={grantBlocked} onClick={() => {
          if (mission && supplier && window.confirm(t('friendlySupplyUI.grantConfirm', { name: supplier.name })))
            setPermission(mission.id, supplier.city_id, true);
        }}>{t('friendlySupplyUI.grant')}</button>
      </fieldset>
      {!missions.isPending && !available.length && <p>{t('friendlySupplyUI.noMissions')}</p>}
      <Pagination offset={missionPage} count={missions.data?.length || 0} size={25} onChange={setMissionPage}/>
      {!contacts.isPending && !contacts.data?.length && <p>{t('friendlySupplyUI.noContacts')}</p>}
      <Pagination offset={contactPage} count={contacts.data?.length || 0} size={25} onChange={setContactPage}/>
    </section>
    <section aria-label={t('friendlySupplyUI.history')}><h3>{t('friendlySupplyUI.history')}</h3>
      <label>{t('friendlySupplyUI.direction')}<select value={direction} disabled={command.busy} onChange={e => {
        setDirection(e.target.value as 'incoming' | 'outgoing'); setPermissionPage(0);
      }}><option value="outgoing">{t('friendlySupplyUI.outgoing')}</option>
        <option value="incoming">{t('friendlySupplyUI.incoming')}</option></select></label>
      <ErrorNotice error={permissions.error} retry={() => void permissions.refetch()}/>
      {permissions.isPending && <p role="status">{t('waiting')}</p>}
      {permissions.data?.length === 0 && <p>{t('friendlySupplyUI.noPermissions')}</p>}
      {permissions.data?.map(p => <article className="rail-card" key={p.id}>
        <p>{p.owner_city_name} → {p.beneficiary_city_name} · {reference(p.recipient_id)}</p>
        <p>{t(p.allowed ? 'friendlySupplyUI.allowed' : 'friendlySupplyUI.revoked')} · {gameDate(p.issued_us, i18n.language)}</p>
        {direction === 'outgoing' && p.allowed && <button className="secondary"
          disabled={blocked || permissions.isError || permissions.isFetching} onClick={() => {
            if (window.confirm(t('friendlySupplyUI.revokeConfirm')))
              setPermission(p.recipient_id, p.beneficiary_city_id, false);
          }}>{t('friendlySupplyUI.revoke')}</button>}
      </article>)}
      <Pagination offset={permissionPage} count={permissions.data?.length || 0} size={25} onChange={setPermissionPage}/>
    </section>
    <section aria-label={t('friendlySupplyUI.recipientTitle')}><h3>{t('friendlySupplyUI.recipientTitle')}</h3>
      <ErrorNotice error={recipients.error} retry={() => void recipients.refetch()}/>
      {recipients.isPending && <p role="status">{t('waiting')}</p>}
      {recipients.data?.length === 0 && <p>{t('friendlySupplyUI.noRecipients')}</p>}
      <label>{t('friendlySupplyUI.recipient')}<select value={recipient?.recipient_id || ''} disabled={command.busy}
        onChange={e => setRecipientId(e.target.value)}><option value="">{t('friendlySupplyUI.chooseRecipient')}</option>
        {recipients.data?.map(r => <option key={r.recipient_id} value={r.recipient_id}>{label(r.owner_city_name, r.recipient_id)}</option>)}
      </select></label>
      <button disabled={blocked || recipients.isError || recipients.isFetching || !recipient}
        onClick={() => setPlanning(recipient!.recipient_id)}>{t('fieldSupplyUI.plan')}</button>
      <Pagination offset={recipientPage} count={recipients.data?.length || 0} size={25}
        onChange={page => { setRecipientPage(page); setPlanning(null); }}/>
      {target && <FieldSupply key={target.recipient_id} city={city} identity={identity} command={command}
        target={{ id: target.recipient_id, label: label(target.owner_city_name, target.recipient_id), unavailable: false, catchingUp: false }}
        stale={stale || recipients.isError} refreshing={refreshing || recipients.isFetching} close={() => setPlanning(null)}/>}
      {planning && !target && recipients.data && !recipients.isError && <p role="status" className="notice">{t('fieldSupplyUI.targetGone')}</p>}
    </section>
  </section>;
}
