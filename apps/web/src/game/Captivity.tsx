import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';

function History({ direction, city, identity, command, blocked }: {
  direction: 'owned' | 'held'; city: City; identity: Identity; command: GameCommand; blocked: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const query = useQuery({ queryKey: ['game', identity.email, 'captures', city.world.id, direction, offset],
    queryFn: () => api.captures(city.world.id, direction, offset), refetchInterval: 5000, retry: false });
  const unavailable = blocked || command.busy || query.isError || query.isFetching || !query.data;
  const format = (quantity: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 })
    .format(quantity / city.quantity_scale);
  const resolve = (row: components['schemas']['CaptureView']) => {
    if (unavailable || row.status !== 'held' || row.release_due_us <= city.clock.game_us || row.remaining_real_us <= 0) return;
    const action = direction === 'owned' ? 'ransom' : 'release';
    if (!window.confirm(t(action === 'ransom' ? 'captivityUI.confirmRansom' : 'captivityUI.confirmRelease', {
      name: t(`commanderNames.${row.call_sign}`), city: row.other_city_name, price: format(row.ransom_quantity),
    }))) return;
    const body: components['schemas']['ResolveCapture'] = { capture_id: row.capture_id, action, confirm: true,
      expected_revision: city.clock.revision };
    command.run(`/worlds/${city.world.id}/commanders/captures/resolve`, body);
  };
  return <section className="panel" aria-label={t(direction === 'owned' ? 'captivityUI.owned' : 'captivityUI.held')}>
    <h3>{t(direction === 'owned' ? 'captivityUI.owned' : 'captivityUI.held')}</h3>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {query.data?.length === 0 && <p>{t('captivityUI.empty')}</p>}
    {query.data?.map(row => <article key={row.capture_id}>
      <h4>{t(`commanderNames.${row.call_sign}`)} · {row.other_city_name}</h4>
      <p>{t(`captureStatuses.${row.status}`)}</p>
      <p>{t('captivityUI.captured', { time: gameDate(row.captured_us, i18n.language) })}</p>
      <p>{t('captivityUI.deadline', { time: gameDate(row.release_due_us, i18n.language) })}</p>
      <p>{t('captivityUI.price', { price: format(row.ransom_quantity) })}</p>
      {row.status === 'held' && <>
        <p>{t('captivityUI.remaining', { time: duration(Math.min(row.remaining_real_us,
          Math.max(0, Math.ceil((row.release_due_us - city.clock.game_us) / city.clock.speed)))) })}</p>
        <button disabled={unavailable || row.remaining_real_us <= 0 || row.release_due_us <= city.clock.game_us}
          onClick={() => resolve(row)}>{t(direction === 'owned' ? 'captivityUI.pay' : 'captivityUI.release')}</button>
      </>}
      {row.resolved_us !== null && <p>{t('captivityUI.resolved', {
        time: gameDate(row.resolved_us, i18n.language), price: format(row.paid_quantity),
      })}</p>}
    </article>)}
    <Pagination offset={offset} count={query.data?.length || 0} size={25} onChange={setOffset}/>
  </section>;
}

export function Captivity(props: { city: City; identity: Identity; command: GameCommand; blocked: boolean }) {
  const { t } = useTranslation();
  return <section><h2>{t('captivityUI.title')}</h2><p>{t('captivityUI.explanation')}</p>
    <History {...props} direction="owned"/>
    <History {...props} direction="held"/>
  </section>;
}
