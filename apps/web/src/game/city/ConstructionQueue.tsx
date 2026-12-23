import {useTranslation} from 'react-i18next';
import type {City} from '../../api/client';
import {duration} from '../common';
import type {GameCommand} from '../useCommand';
import {activeConstructionJobs, jobTimerLabel} from './construction';

export function ConstructionQueue({city, command, blocked, gameUs, onGoToPlot}: {
  city: City; command: GameCommand; blocked: boolean; gameUs: number;
  onGoToPlot?: (plotNumber: number) => void;
}) {
  const {t} = useTranslation();
  const active = activeConstructionJobs(city);
  return <section className="panel queue" aria-labelledby="queue-heading"><div className="section-heading"><h2 id="queue-heading">{t('constructionQueue')}</h2>
    <span>{active.length} / {city.construction_capacity}</span></div>
    {active.length === 0 && <p>{t('noJobs')}</p>}
    {active.map(job => <article className="queue-row" key={job.id}><div><strong>{t(`buildings.${job.building}`)}</strong>
      <p>{t('selectedPlot', {number: job.plot + 1})} · {t('level', {number: job.target_level})}{job.kind === 'repair' && ` · ${t('survivalUI.repair')}`}</p>
      {job.paused_reason && <p className="shortage">{t(`pauseReasons.${job.paused_reason}`)}</p>}
      {job.remaining_work_us == null && <progress aria-label={t('constructionProgress')} max={job.due_us - job.started_us} value={Math.min(job.due_us - job.started_us, Math.max(0, gameUs - job.started_us))}/>}</div>
      <strong className="timer">{job.paused_reason ? t('survivalUI.paused') : jobTimerLabel(job, gameUs)}</strong>
      {onGoToPlot && <button type="button" className="secondary" onClick={() => onGoToPlot(job.plot)}>{t('cityTrial.showPlot', {number: job.plot + 1})}</button>}
      <button className="secondary" disabled={blocked} onClick={() => command.run(`/worlds/${city.world.id}/jobs/${job.id}/cancel`, {expected_revision: city.clock.revision})}>{t('cancelConstruction')}</button>
    </article>)}<p className="muted">{t('refundExplanation', {percent: city.cancel_refund_percent})}</p>
  </section>;
}