import { FactionEffects } from './FactionEffects';
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City as CityState, type Identity } from '../api/client';
import { duration, ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';
import { Survival } from './Survival';
import { Quests } from './Quests';
import { Standings } from './Standings';

export function City({ city, identity, command, stale }: {
  city: CityState; identity: Identity; command: GameCommand; stale: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [plotNumber, setPlot] = useState(0);
  const [choice, setChoice] = useState('');
  const [showLedger, setShowLedger] = useState(false);
  const [offset, setOffset] = useState(0);
  const [gameUs, setGameUs] = useState(city.clock.game_us);
  useEffect(() => {
    const start = performance.now();
    const tick = () => setGameUs(city.clock.game_us + (city.clock.paused ? 0 :
      Math.floor((performance.now() - start) * 1000) * city.clock.speed));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [city.clock]);
  const ledger = useQuery({ queryKey: ['game', identity.email, 'ledger', city.world.id, offset],
    queryFn: () => api.ledger(city.world.id, offset), enabled: showLedger, refetchInterval: showLedger ? 5000 : false });
  const season = useQuery({
    queryKey: ['game', identity.email, 'season', city.world.id],
    queryFn: () => api.season(city.world.id),
    enabled: city.world.mode === 'development' || city.alliance_available,
    refetchInterval: query => query.state.data && !query.state.data.successor_id ? 5000 : false,
  });
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  const active = city.jobs.filter(job => job.status === 'active');
  const plot = city.plots.find(p => p.number === plotNumber)!;
  const plotJob = active.find(job => job.plot === plotNumber);
  const quote = plot.quotes.find(q => q.building === choice) || plot.quotes.find(q => q.research_unlocked !== false) || plot.quotes[0];
  const insufficient = quote && Object.entries(quote.cost).some(([resource, cost]) => city.balances[resource] < cost);
  const blocked = command.busy || stale || city.catching_up;
  const full = active.length >= city.construction_capacity;
  return <>
    <div className="resource-strip" aria-label={t('resources')}>{Object.entries(city.balances).map(([resource, amount]) =>
      <div key={resource}><span>{t(`resourcesNames.${resource}`)}</span><strong>{format(amount)}</strong>
        {city.survival && <small className={city.survival.resources[resource].net_per_hour < 0 ? 'shortage' : 'muted'}>
          {t('survivalUI.perHour', { value: format(city.survival.resources[resource].net_per_hour) })}</small>}</div>)}</div>
    <div className="section-heading city-heading"><div><p className="eyebrow">{city.world.name} · ×{city.clock.speed} · {t(`factions.${city.faction}`)}</p>
      <h1>{city.name}</h1></div><div className="city-clock"><span>{t('worldTime')}</span><time>{gameDate(gameUs, i18n.language)}</time></div></div>
    <FactionEffects profile={city.faction_effects}/>
    {(city.world.mode === 'development' || city.alliance_available) && <ErrorNotice error={season.error} retry={() => void season.refetch()}/>}
    {season.data && !season.isError && <p className="notice">
      {t('season.status', { phase: t(`season.${season.data.phase ?? 'scheduleEnded'}`),
        end: gameDate(season.data.end_us, i18n.language) })}
    </p>}
    {season.data?.successor_id && !season.isError && <p className="notice">{t('season.successorAvailable')}</p>}
    {season.data && !season.isError && <Quests key={city.world.id} world={city.world.id}
      email={identity.email} command={command} active={season.data.phase !== null}/>}
    {(season.data?.phase || season.data?.archived) && !season.isError &&
      <Standings world={city.world.id} email={identity.email} archived={season.data.archived}/>}
    <div className="city-metrics"><span>{t('population')}: <strong>{city.population}</strong></span><span>{t('workforce')}: <strong>{city.workforce}</strong></span>
      <span>{t('constructionWorkers')}: <strong>{city.construction_workers}</strong></span><span>{t('storagePerResource')}: <strong>{format(city.capacity)}</strong></span></div>
    {city.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
    <Survival key={city.id} city={city} command={command} blocked={blocked}/>
    <div className="city-layout"><section className="city-map panel" aria-labelledby="plots-heading">
      <div className="section-heading"><h2 id="plots-heading">{t('cityPlots')}</h2><span className="eyebrow">{t('heatRings')}</span></div>
      <div className="plot-grid">{city.plots.map(p => {
        const job = active.find(j => j.plot === p.number);
        return <button key={p.number} className={`plot ${p.number === 0 ? 'generator-plot' : ''} ${!p.unlocked ? 'locked' : ''}`}
          aria-pressed={p.number === plotNumber} aria-label={t('plotLabel', { number: p.number + 1, building: t(p.building ? `buildings.${p.building}` : 'emptyPlot') })}
          onClick={() => { setPlot(p.number); setChoice(''); }}>
          <span className="plot-number">{String(p.number + 1).padStart(2, '0')} / {t('ring', { number: p.ring })}</span>
          <span className={`building-mark mark-${p.building || 'empty'}`} aria-hidden="true"/>
          <strong>{t(p.building ? `buildings.${p.building}` : 'emptyPlot')}</strong>
          <span>{!p.unlocked ? t('lockedPlot') : job ? t('buildingInProgress') : t('level', { number: p.level })}</span>
        </button>;
      })}</div>
    </section><aside className="panel plot-details" aria-labelledby="plot-heading"><p className="eyebrow">{t('selectedPlot', { number: plot.number + 1 })}</p>
      <h2 id="plot-heading">{t(plot.building ? `buildings.${plot.building}` : 'emptyPlot')}</h2>
      <p>{t(plot.building ? `buildingDescriptions.${plot.building}` : 'emptyPlotDescription')}</p>
      {city.survival && plot.building && plot.level > 0 && <p>{t('survivalUI.buildingStatus', {
        condition: (plot.condition ?? 1000) / 10, temperature: ((plot.temperature_centi ?? 0) / 100).toFixed(1), workers: plot.workers })}</p>}
      {!plot.unlocked ? <p className="notice">{t('unlockPlots')}</p> : plotJob ? <><p>{t('buildingInProgress')} · {t('level', { number: plotJob.target_level })}</p>
        <strong className="timer">{duration(plotJob.due_us - gameUs)}</strong></> : quote ? <form onSubmit={event => {
          event.preventDefault(); command.run(`/worlds/${city.world.id}/city/construction`, {
            plot: plot.number, building: quote.building, expected_revision: city.clock.revision });
        }}>
        {!plot.building && <label>{t('buildingType')}<select value={quote.building} onChange={event => setChoice(event.target.value)}>
          {plot.quotes.map(q => <option key={q.building} value={q.building}>{t(`buildings.${q.building}`)}</option>)}</select></label>}
        {!plot.building && <p>{t(`buildingDescriptions.${quote.building}`)}</p>}
        <p>{t('targetLevel', { number: quote.target_level })} · {duration(quote.duration_us)}</p>
        <dl className="cost-list">{Object.entries(quote.cost).map(([resource, amount]) => <div key={resource}>
          <dt>{t(`resourcesNames.${resource}`)}</dt><dd className={city.balances[resource] < amount ? 'shortage' : ''}>{format(amount)}</dd></div>)}</dl>
        {quote.research_requirement && <p className={quote.research_unlocked === false ? 'notice' : 'muted'}>{t(quote.research_unlocked === false ? 'buildingResearch.required' : 'buildingResearch.completed', { technology: t(`technologies.${quote.research_requirement}`) })}</p>}
        {insufficient && <p className="shortage">{t('errors.insufficient_resources')}</p>}
        {full && <p className="notice">{t('errors.construction_capacity')}</p>}
        <button disabled={blocked || full || insufficient || quote.research_unlocked === false}>{t(plot.building ? 'upgradeBuilding' : 'constructBuilding')}</button>
      </form> : <p className="notice">{t('maxLevel')}</p>}
      {plot.repair_quote && !plotJob && <form className="repair-form" onSubmit={event => {
        event.preventDefault(); command.run(`/worlds/${city.world.id}/city/repair`, {
          plot: plot.number, expected_condition: plot.condition, expected_revision: city.clock.revision });
      }}><h3>{t('survivalUI.repair')}</h3><p>{t('survivalUI.repairExplanation')} · {duration(plot.repair_quote.duration_us)}</p>
        <dl className="cost-list">{Object.entries(plot.repair_quote.cost).map(([resource, amount]) => <div key={resource}>
          <dt>{t(`resourcesNames.${resource}`)}</dt><dd>{format(amount)}</dd></div>)}</dl>
        <button disabled={blocked || full || Object.entries(plot.repair_quote.cost).some(([r, amount]) => city.balances[r] < amount)}>{t('survivalUI.repair')}</button>
      </form>}
    </aside></div>
    <section className="panel queue" aria-labelledby="queue-heading"><div className="section-heading"><h2 id="queue-heading">{t('constructionQueue')}</h2>
      <span>{active.length} / {city.construction_capacity}</span></div>
      {active.length === 0 && <p>{t('noJobs')}</p>}
      {active.map(job => <article className="queue-row" key={job.id}><div><strong>{t(`buildings.${job.building}`)}</strong>
        <p>{t('selectedPlot', { number: job.plot + 1 })} · {t('level', { number: job.target_level })}{job.kind === 'repair' && ` · ${t('survivalUI.repair')}`}</p>
        {job.paused_reason && <p className="shortage">{t(`pauseReasons.${job.paused_reason}`)}</p>}
        {job.remaining_work_us == null && <progress aria-label={t('constructionProgress')} max={job.due_us - job.started_us} value={Math.min(job.due_us - job.started_us, Math.max(0, gameUs - job.started_us))}/>}</div>
        <strong className="timer">{job.paused_reason ? t('survivalUI.paused') : duration(job.due_us - gameUs)}</strong>
        <button className="secondary" disabled={blocked} onClick={() => command.run(`/worlds/${city.world.id}/jobs/${job.id}/cancel`, { expected_revision: city.clock.revision })}>{t('cancelConstruction')}</button>
      </article>)}<p className="muted">{t('refundExplanation', { percent: city.cancel_refund_percent })}</p>
    </section>
    <section className="panel"><button className="secondary" aria-expanded={showLedger} onClick={() => setShowLedger(value => !value)}>{t('resourceLedger')}</button>
      {showLedger && <><h2>{t('resourceLedger')}</h2><ErrorNotice error={ledger.error} retry={() => void ledger.refetch()}/>
        {ledger.isPending && <p role="status">{t('waiting')}</p>}
        {ledger.data?.length === 0 && <p>{t('emptyLedger')}</p>}
        <div className="table-scroll"><table><thead><tr><th>{t('worldTime')}</th><th>{t('resource')}</th><th>{t('change')}</th><th>{t('reason')}</th></tr></thead>
          <tbody>{ledger.data?.map(entry => <tr key={entry.id}><td>{gameDate(entry.game_us, i18n.language)}</td><td>{t(`resourcesNames.${entry.resource}`)}</td>
            <td>{entry.delta > 0 ? '+' : ''}{format(entry.delta)}</td><td>{t(`ledgerReasons.${entry.reason}`, { defaultValue: t('other') })}</td></tr>)}</tbody></table></div>
        {ledger.data && <Pagination offset={offset} count={ledger.data.length} size={25} onChange={setOffset}/>}</>}
    </section>
  </>;
}
