import {useTranslation} from 'react-i18next';
import type {City} from '../../api/client';
import {duration} from '../common';
import type {GameCommand} from '../useCommand';
import {jobTimerLabel, plotConstructionJob, resolvePlotQuote} from './construction';

export function PlotDetails({city, plotNumber, choice, onChoice, command, blocked, gameUs, format, timerMode = 'classic'}: {
  city: City; plotNumber: number; choice: string; onChoice: (building: string) => void;
  command: GameCommand; blocked: boolean; gameUs: number; format: (amount: number) => string;
  /** Classic screen keeps the historical timer label even while paused. */
  timerMode?: 'classic' | 'trial';
}) {
  const {t} = useTranslation();
  const plot = city.plots.find(p => p.number === plotNumber)!;
  const plotJob = plotConstructionJob(city, plotNumber);
  const quote = resolvePlotQuote(city, plotNumber, choice);
  const insufficient = quote && Object.entries(quote.cost).some(([resource, cost]) => city.balances[resource] < cost);
  const full = city.jobs.filter(job => job.status === 'active').length >= city.construction_capacity;
  return <>
    <p className="eyebrow">{t('selectedPlot', {number: plot.number + 1})}</p>
    <h2 id="plot-heading">{t(plot.building ? `buildings.${plot.building}` : 'emptyPlot')}</h2>
    <p>{t(plot.building ? `buildingDescriptions.${plot.building}` : 'emptyPlotDescription')}</p>
    {city.survival && plot.building && plot.level > 0 && <p>{t('survivalUI.buildingStatus', {
      condition: (plot.condition ?? 1000) / 10, temperature: ((plot.temperature_centi ?? 0) / 100).toFixed(1), workers: plot.workers})}</p>}
    {!plot.unlocked ? <p className="notice">{t('unlockPlots')}</p> : plotJob ? <><p>{t('buildingInProgress')} · {t('level', {number: plotJob.target_level})}</p>
      <strong className="timer">{timerMode === 'trial' && plotJob.paused_reason
        ? t('survivalUI.paused')
        : timerMode === 'classic'
          ? duration(Math.max(0, plotJob.due_us - gameUs))
          : jobTimerLabel(plotJob, gameUs)}</strong></> : quote ? <form onSubmit={event => {
        event.preventDefault(); command.run(`/worlds/${city.world.id}/city/construction`, {
          plot: plot.number, building: quote.building, expected_revision: city.clock.revision});
      }}>
      {!plot.building && <label>{t('buildingType')}<select value={quote.building} onChange={event => onChoice(event.target.value)}>
        {plot.quotes.map(q => <option key={q.building} value={q.building}>{t(`buildings.${q.building}`)}</option>)}</select></label>}
      {!plot.building && <p>{t(`buildingDescriptions.${quote.building}`)}</p>}
      <p>{t('targetLevel', {number: quote.target_level})} · {duration(quote.duration_us)}</p>
      <dl className="cost-list">{Object.entries(quote.cost).map(([resource, amount]) => <div key={resource}>
        <dt>{t(`resourcesNames.${resource}`)}</dt><dd className={city.balances[resource] < amount ? 'shortage' : ''}>{format(amount)}</dd></div>)}</dl>
      {quote.research_requirement && <p className={quote.research_unlocked === false ? 'notice' : 'muted'}>{t(quote.research_unlocked === false ? 'buildingResearch.required' : 'buildingResearch.completed', {technology: t(`technologies.${quote.research_requirement}`)})}</p>}
      {insufficient && <p className="shortage">{t('errors.insufficient_resources')}</p>}
      {full && <p className="notice">{t('errors.construction_capacity')}</p>}
      <button disabled={blocked || full || insufficient || quote.research_unlocked === false}>{t(plot.building ? 'upgradeBuilding' : 'constructBuilding')}</button>
    </form> : <p className="notice">{t('maxLevel')}</p>}
    {plot.repair_quote && !plotJob && <form className="repair-form" onSubmit={event => {
      event.preventDefault(); command.run(`/worlds/${city.world.id}/city/repair`, {
        plot: plot.number, expected_condition: plot.condition, expected_revision: city.clock.revision});
    }}><h3>{t('survivalUI.repair')}</h3><p>{t('survivalUI.repairExplanation')} · {duration(plot.repair_quote.duration_us)}</p>
      <dl className="cost-list">{Object.entries(plot.repair_quote.cost).map(([resource, amount]) => <div key={resource}>
        <dt>{t(`resourcesNames.${resource}`)}</dt><dd>{format(amount)}</dd></div>)}</dl>
      <button disabled={blocked || full || Object.entries(plot.repair_quote.cost).some(([r, amount]) => city.balances[r] < amount)}>{t('survivalUI.repair')}</button>
    </form>}
  </>;
}