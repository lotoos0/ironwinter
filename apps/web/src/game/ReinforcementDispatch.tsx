import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { duration, ErrorNotice, Pagination } from './common';
import { TravelEffects } from './TravelEffects';
import type { GameCommand } from './useCommand';

export function ReinforcementDispatch({ city, identity, command, blocked }: {
  city: City; identity: Identity; command: GameCommand; blocked: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [page, setPage] = useState(0);
  const [recipientId, setRecipientId] = useState('');
  const [armyId, setArmyId] = useState('');
  const [period, setPeriod] = useState(String(Math.min(3600, city.reinforcement_rules?.maximum_station_seconds || 0)));
  const wid = city.world.id;
  const permissions = useQuery({ queryKey: ['game', identity.email, 'reinforcement-permissions', wid, 'incoming', page],
    queryFn: () => api.reinforcementPermissions(wid, 'incoming', page), refetchInterval: 10000, retry: false });
  const military = useQuery({ queryKey: ['game', identity.email, 'military', wid],
    queryFn: () => api.military(wid), refetchInterval: 5000, retry: false });
  const received = permissions.data?.filter(row => row.allowed) || [];
  const recipient = received.find(row => row.other_city_id === recipientId);
  const armies = military.data?.armies.filter(row => row.kind === 'field' && row.status === 'stationed'
    && row.units.some(stack => stack.count > 0)) || [];
  const army = armies.find(row => row.id === armyId);
  useEffect(() => {
    if (armyId && military.data && !military.data.catching_up && !army) setArmyId('');
  }, [armyId, army, military.data]);
  const seconds = /^\d+$/.test(period.trim()) ? Number(period) : NaN;
  const valid = Number.isSafeInteger(seconds) && seconds >= 0 && seconds <= (city.reinforcement_rules?.maximum_station_seconds || 0);
  const locked = blocked || command.busy || military.isError || military.isFetching || !!military.data?.catching_up
    || permissions.isError || permissions.isFetching;
  const quote = useQuery({ queryKey: ['game', identity.email, 'reinforcement-quote', wid, army?.id, recipient?.other_city_id, recipient?.id, seconds],
    queryFn: () => api.reinforcementQuote(wid, army!.id, recipient!.other_city_id, recipient!.id, seconds),
    enabled: !!army && !!recipient && valid && !command.busy && !city.catching_up
      && !military.data?.catching_up && !military.isError && !permissions.isError,
    staleTime: 10000, refetchInterval: 10000, retry: false, refetchOnWindowFocus: false });
  const preview = army && recipient && valid ? quote.data : undefined;
  const outdated = !!preview && preview.world_revision < city.clock.revision;
  const affordable = preview && Object.entries(preview.cost).every(([resource, amount]) => (city.balances[resource] || 0) >= amount);
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  return <section className="panel reinforcement-dispatch" aria-label={t('reinforcementControls.send')}>
    <h3>{t('reinforcementControls.send')}</h3><p>{t('reinforcementControls.risk')}</p>
    <p>{t('reinforcementControls.orderLimit', { count: city.reinforcement_rules?.maximum_active_orders })}</p>
    <ErrorNotice error={permissions.error} retry={() => void permissions.refetch()}/>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {(permissions.isPending || military.isPending) && <p role="status">{t('waiting')}</p>}
    {!permissions.isPending && received.length === 0 && <p>{t('reinforcementControls.noRecipients')}</p>}
    {!military.isPending && armies.length === 0 && <p>{t('reinforcementControls.noArmy')}</p>}
    <label>{t('reinforcementControls.recipient')}<select value={recipient?.other_city_id || ''} disabled={locked}
      onChange={event => setRecipientId(event.target.value)}><option value="">{t('reinforcementControls.chooseCity')}</option>
      {received.map(row => <option key={row.id} value={row.other_city_id}>{row.other_city_name}</option>)}
    </select></label>
    <Pagination offset={page} count={permissions.data?.length || 0} size={25} onChange={next => { setPage(next); setRecipientId(''); }}/>
    <label>{t('reinforcementControls.army')}<select value={army?.id || ''} disabled={locked}
      onChange={event => setArmyId(event.target.value)}><option value="">{t('reinforcementControls.chooseArmy')}</option>
      {armies.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
    </select></label>
    <label>{t('reinforcementControls.seconds')}<input inputMode="numeric" value={period} disabled={blocked || command.busy}
      aria-invalid={!valid} onChange={event => setPeriod(event.target.value)}/></label>
    <p>{t('reinforcementControls.periodLimit', { seconds: city.reinforcement_rules?.maximum_station_seconds })}</p>
    {!valid && <p className="notice">{t('reinforcementControls.invalidPeriod')}</p>}
    <ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>
    {army && recipient && valid && quote.isPending && <p role="status">{t('waiting')}</p>}
    {preview && <>
      <h4>{preview.recipient_city_name}</h4>
      <p>{t('reinforcementControls.periodReal', { time: duration(seconds * 1000000 / city.clock.speed) })}</p>
      <p>{t('reinforcementControls.travel', { outward: duration(preview.outward_us / city.clock.speed), total: duration(preview.duration_us / city.clock.speed) })}</p>
      <h4>{t('reinforcementControls.reservation')}</h4><dl className="cost-list">
        {Object.entries(preview.cost).map(([resource, amount]) => <div key={resource}><dt>{t(`resourcesNames.${resource}`)}</dt><dd>{format(amount)}</dd></div>)}
      </dl><TravelEffects effects={preview.modifiers}/>
      {!affordable && <p className="shortage">{t('errors.insufficient_resources')}</p>}
      {outdated && <p className="notice">{t('reinforcementControls.staleQuote')}</p>}
      <button disabled={locked || quote.isError || quote.isFetching || !affordable || outdated} onClick={() => {
        if (window.confirm(t('reinforcementControls.dispatchConfirm', { name: preview.recipient_city_name })))
          command.run(`/worlds/${wid}/missions/reinforcement`, {
            army_id: army!.id, recipient_city_id: recipient!.other_city_id, expected_permission_id: preview.permission_id,
            station_seconds: seconds, confirm_risk: true, expected_revision: preview.world_revision,
          } satisfies components['schemas']['ReinforcementCommand'], () => setArmyId(''));
      }}>{t('reinforcementControls.dispatch')}</button>
    </>}
  </section>;
}
