import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';

const integer = (value: string, maximum: number) => /^\d+$/.test(value) && Number.isSafeInteger(Number(value))
  && Number(value) <= maximum;

export function Interceptions({ city, identity, command, blocked, onReport }: {
  city: City; identity: Identity; command: GameCommand; blocked: boolean; onReport: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const wid = city.world.id;
  const [offset, setOffset] = useState(0);
  const [scanX, setScanX] = useState('');
  const [scanY, setScanY] = useState('');
  const [army, setArmy] = useState('');
  const [target, setTarget] = useState('');
  const [x, setX] = useState('');
  const [y, setY] = useState('');
  const [seconds, setSeconds] = useState('0');
  const scanValid = (!scanX && !scanY) || (integer(scanX, 255) && integer(scanY, 255));
  const contacts = useQuery({ queryKey: ['game', identity.email, 'formations', wid, offset, scanX, scanY],
    queryFn: () => api.formations(wid, offset, scanX ? Number(scanX) : undefined, scanY ? Number(scanY) : undefined),
    enabled: scanValid && !command.busy, refetchInterval: 5000, retry: false });
  const military = useQuery({ queryKey: ['game', identity.email, 'military', wid],
    queryFn: () => api.military(wid), refetchInterval: 5000, retry: false });
  const armies = military.data?.armies.filter(a => a.kind === 'field' && a.status === 'stationed' && a.units.some(u => u.count > 0)) || [];
  const eligible = armies.some(a => a.id === army);
  const contact = scanValid ? contacts.data?.contacts.find(c => c.mission_id === target) : undefined;
  const valid = integer(x, 255) && integer(y, 255) && integer(seconds, city.interception_rules?.maximum_patrol_seconds ?? 0);
  const quote = useQuery({ queryKey: ['game', identity.email, 'interception-quote', wid, army, target, x, y, seconds, city.clock.revision],
    queryFn: () => api.interceptionQuote(wid, army, target, Number(x), Number(y), Number(seconds)),
    enabled: eligible && !!contact && valid && !command.busy, refetchInterval: 5000, retry: false });
  const disabled = blocked || command.busy || city.catching_up || !eligible || !contact || !valid
    || contacts.isError || contacts.isFetching || !!contacts.data?.catching_up
    || military.isError || military.isFetching || !!military.data?.catching_up
    || quote.isError || quote.isFetching || !quote.data || quote.data.world_revision !== city.clock.revision;
  function dispatch() {
    if (disabled || !quote.data) return;
    if (window.confirm(t('interceptionUI.confirm', { name: quote.data.target_city_name, x: Number(x), y: Number(y), seconds: Number(seconds) }))) {
      command.run(`/worlds/${wid}/missions/interception`, { army_id: army, target_mission_id: target,
        x: Number(x), y: Number(y), patrol_seconds: Number(seconds), confirm_losses: true,
        expected_pair_revision: quote.data.pair_revision, expected_revision: quote.data.world_revision
      } satisfies components['schemas']['InterceptionCommand']);
    }
  }
  return <section className="panel" aria-label={t('interceptionUI.title')}><h2>{t('interceptionUI.title')}</h2>
    <p>{t('interceptionUI.rules', { limit: city.interception_rules?.maximum_active_orders,
      seconds: city.interception_rules?.maximum_patrol_seconds })}</p>
    <p className="notice">{t('interceptionUI.risk')}</p>
    <p>{t('interceptionUI.scanHelp')}</p>
    <div className="action-buttons">{([['x', scanX, setScanX], ['y', scanY, setScanY]] as const).map(([axis, value, set]) =>
      <label key={axis}>{t(`interceptionUI.scan${axis.toUpperCase()}`)}<input type="number" min="0" max="255" step="1" value={value}
        disabled={command.busy} onChange={e => { set(e.target.value); setOffset(0); setTarget(''); }}/></label>)}</div>
    {!scanValid && <p role="alert">{t('interceptionUI.invalidScan')}</p>}
    <ErrorNotice error={contacts.error} retry={() => void contacts.refetch()}/>
    {contacts.isPending && scanValid && <p role="status">{t('waiting')}</p>}
    {contacts.data?.catching_up && <p role="status">{t('catchingUp')}</p>}
    {scanValid && <><label>{t('interceptionUI.target')}<select value={contact ? target : ''} disabled={command.busy || contacts.isError || contacts.isFetching}
      onChange={e => { const found = contacts.data?.contacts.find(c => c.mission_id === e.target.value); setTarget(e.target.value);
        if (found) { setX(String(found.position.x)); setY(String(found.position.y)); } }}>
      <option value="">{t('interceptionUI.chooseTarget')}</option>
      {contacts.data?.contacts.map(c => <option key={c.mission_id} value={c.mission_id}>
        {c.city_name} ({c.position.x}, {c.position.y}) · {gameDate(c.observed_us, i18n.language)}</option>)}
    </select></label>
    {contacts.data?.contacts.length === 0 && <p>{t('interceptionUI.emptyContacts')}</p>}
    <Pagination offset={offset} count={contacts.data?.contacts.length || 0} size={25} onChange={page => { setOffset(page); setTarget(''); }}/></>}
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    <label>{t('cityAttackUI.army')}<select value={eligible ? army : ''} disabled={command.busy} onChange={e => setArmy(e.target.value)}>
      <option value="">{t('cityAttackUI.chooseArmy')}</option>{armies.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
    </select></label>
    <div className="action-buttons">{([['x', x, setX], ['y', y, setY], ['seconds', seconds, setSeconds]] as const).map(([field, value, set]) =>
      <label key={field}>{t(`interceptionUI.${field}`)}<input type="number" min="0" step="1"
        max={field === 'seconds' ? city.interception_rules?.maximum_patrol_seconds : 255} value={value}
        disabled={command.busy} onChange={e => set(e.target.value)}/></label>)}</div>
    {!valid && <p>{t('interceptionUI.invalidPlan')}</p>}
    {contact && eligible && valid && <><ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
      {quote.isPending && <p role="status">{t('waiting')}</p>}
      {quote.data && <div className="notice"><h3>{quote.data.target_city_name}</h3>
        <p>{t('interceptionUI.observed', { x: quote.data.observed_target.x, y: quote.data.observed_target.y,
          time: gameDate(quote.data.observed_us, i18n.language) })}</p>
        <p>{t('cityAttackUI.travel', { outward: duration(quote.data.outward_us), total: duration(quote.data.duration_us) })}</p>
        {Object.entries(quote.data.cost).map(([resource, amount]) => <p key={resource}>{t(`resourcesNames.${resource}`)}: {
          new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale)}</p>)}
      </div>}</>}
    <button disabled={disabled} onClick={dispatch}>{t('interceptionUI.dispatch')}</button>
    <p>{t('interceptionUI.returnHelp')}</p>
    <InterceptionHistory city={city} identity={identity} direction="outgoing" onReport={onReport}/>
    <InterceptionHistory city={city} identity={identity} direction="incoming" onReport={onReport}/>
  </section>;
}

function InterceptionHistory({ city, identity, direction, onReport }: {
  city: City; identity: Identity; direction: 'outgoing' | 'incoming'; onReport: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const query = useQuery({ queryKey: ['game', identity.email, 'interceptions', city.world.id, direction, offset],
    queryFn: () => api.interceptions(city.world.id, direction, offset), refetchInterval: 5000, retry: false });
  return <section aria-label={t(`interceptionUI.${direction}`)}><h3>{t(`interceptionUI.${direction}`)}</h3>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {query.data?.length === 0 && <p>{t('interceptionUI.emptyHistory')}</p>}
    {query.data?.map(row => <article className="rail-card" key={row.id}><h4>{row.other_city_name}</h4>
      <p>{t('interceptionUI.point', { x: row.position.x, y: row.position.y })}</p>
      {row.phase && <p>{t(`interceptionPhases.${row.phase}`)}</p>}
      {row.resolution && <p>{t(`interceptionOutcomes.${row.resolution}`)}</p>}
      {row.expires_us != null && <p>{t('interceptionUI.expires', { time: gameDate(row.expires_us, i18n.language) })}</p>}
      {row.battle_id && <button className="secondary" disabled={query.isError || query.isFetching}
        onClick={() => onReport(row.battle_id!)}>{t('expeditionUI.report')}</button>}
    </article>)}
    <Pagination offset={offset} count={query.data?.length || 0} size={25} onChange={setOffset}/>
  </section>;
}
