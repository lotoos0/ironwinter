import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api } from '../api/client';
import type { components } from '../api/schema';
import { ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';

export function Quests({ world, email, command, active }: {
  world: string; email: string; command: GameCommand; active: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [showHistory, setShowHistory] = useState(false);
  const quests = useQuery({ queryKey: ['game', email, 'quests', world], queryFn: () => api.quests(world),
    enabled: active, refetchInterval: active ? 5000 : false });
  const history = useQuery({ queryKey: ['game', email, 'quest-history', world, offset],
    queryFn: () => api.questHistory(world, offset), enabled: showHistory });
  return <section className="panel" aria-label={t('quests.title')}>
    <h2 id="quest-heading" tabIndex={-1}>{t('quests.title')}</h2>
    {active && <ErrorNotice error={quests.error} retry={() => void quests.refetch()}/>}
    {active && quests.isPending && <p role="status">{t('waiting')}</p>}
    {active && !quests.isError && quests.data?.map(item => <article className="rail-card" key={item.quest}>
      <strong>{t(`quests.${item.quest}`)}</strong>
      <p>{t(`quests.${item.cadence}`)} · {t('quests.until', {
        time: gameDate(item.period_end_us, i18n.language),
      })}</p>
      {item.claimed ? <p>{t('quests.claimed')}</p> : item.completed
        ? <button disabled={command.busy} onClick={() => command.run(`/worlds/${world}/quests/claim`, {
          quest: item.quest, period_start_us: item.period_start_us,
        } satisfies components['schemas']['ClaimQuest'])}>{t('quests.claim')}</button>
        : <p>{t('quests.open')}</p>}
    </article>)}
    <button className="secondary" aria-expanded={showHistory} onClick={() => setShowHistory(!showHistory)}>
      {t('quests.history')}
    </button>
    {showHistory && <>
      <ErrorNotice error={history.error} retry={() => void history.refetch()}/>
      {history.isPending && <p role="status">{t('waiting')}</p>}
      {!history.isError && history.data && <>
        {history.data.length === 0 && <p>{t('quests.empty')}</p>}
        <ul>{history.data.map(item => <li key={item.quest + ':' + item.period_start_us}>
          {t(`quests.${item.quest}`)} · {gameDate(item.claimed_us, i18n.language)}
        </li>)}</ul>
        {(offset > 0 || history.data.length === 25) && <Pagination offset={offset} count={history.data.length}
          size={25} onChange={setOffset}/>}
      </>}
    </>}
  </section>;
}
