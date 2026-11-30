import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { GameCommand } from './useCommand';
import { duration, ErrorNotice } from './common';

export function Research({ city, identity, command, stale }: {
  city: City; identity: Identity; command: GameCommand; stale: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [branch, setBranch] = useState('all');
  const query = useQuery({ queryKey: ['game', identity.email, 'research', city.world.id],
    queryFn: () => api.research(city.world.id), refetchInterval: 3000, retry: false });
  const state = query.data;
  const blocked = stale || query.isError || command.busy || !state || state.catching_up;
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 })
    .format(amount / (state?.quantity_scale || 1000));
  return <main>
    <h1>{t('researchUI.title')}</h1><p>{t('researchUI.explanation')}</p>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {state && <>
      <p>{t('researchUI.facility', { level: state.facility_level })}</p>
      {state.research_support_enabled && <section className="notice"><p>{t('researchUI.postSupport', { percent: state.research_support_permille / 10 })}</p><p>{t('researchUI.postExplanation')}</p></section>}
      {state.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
      <section className="panel"><h2>{t('researchUI.queue')}</h2>
        {!state.jobs.some(job => job.status === 'active') && <p>{t('researchUI.none')}</p>}
        {state.jobs.filter(job => job.status === 'active').map(job => <article key={job.id}>
          <h3>{t(`technologies.${job.technology}`)}</h3>
          <p>{t('researchUI.work', { duration: duration(job.remaining_work_us) })}</p>
          {job.paused_reason ? <p className="shortage">{t(`pauseReasons.${job.paused_reason}`)}</p>
            : job.due_us !== null && <p>{t('militaryUI.estimate', { duration: duration((job.due_us - state.clock.game_us) / state.clock.speed) })}</p>}
          <button className="secondary" disabled={blocked} onClick={() => command.run(`/worlds/${city.world.id}/jobs/${job.id}/cancel`,
            { expected_revision: state.clock.revision })}>{t('researchUI.cancel', { percent: state.cancel_refund_percent })}</button>
        </article>)}
      </section>
      <section className="panel"><h2>{t('researchUI.bonus')}</h2>
        <ul>{Object.entries(state.output_bonuses).filter(([, bonus]) => bonus > 0).map(([resource, bonus]) =>
          <li key={resource}>{t('researchUI.output', { resource: t(`resourcesNames.${resource}`), percent: bonus / 10 })}</li>)}</ul>
        <ul>{Object.entries(state.modifiers).filter(([, bonus]) => bonus > 0).map(([key, bonus]) =>
          <li key={key}>{t(`researchModifiers.${key}`, { value: key === 'mission_speed_permille' ? new Intl.NumberFormat(i18n.language, { signDisplay: 'always' }).format(bonus / 10) : bonus / (key === 'insulation_centi' ? 100 : key.endsWith('_permille') ? 10 : 1) })}</li>)}</ul>
      </section>
      <label>{t('researchUI.branch')}<select value={branch} onChange={event => setBranch(event.target.value)}>
        <option value="all">{t('researchUI.allBranches')}</option>
        {['industrial', 'thermal', 'military', 'logistics', 'science', 'intelligence'].map(value => <option key={value} value={value}>{t(`researchBranches.${value}`)}</option>)}
      </select></label>
      <div className="research-grid">{state.options.filter(option => branch === 'all' || option.definition.branch === branch).map(option => <section className="panel" key={option.technology}>
        <h2>{t(`technologies.${option.technology}`)}</h2><p>{t(`researchUI.${option.status}`)}</p>
        <p>{t('researchUI.facility', { level: option.definition.facility_level })}</p>
        {(option.definition.requires ?? []).length > 0 && <p>{t('researchUI.prerequisites')}: {(option.definition.requires ?? []).map(name => t(`technologies.${name}`)).join(' · ')}</p>}
        {option.definition.faction && <p>{t(`factions.${option.definition.faction}`)}</p>}
        <ul>{Object.entries(option.definition.output_permille ?? {}).map(([resource, bonus]) =>
          <li key={resource}>{t('researchUI.output', { resource: t(`resourcesNames.${resource}`), percent: bonus / 10 })}</li>)}
          {(option.definition.unlock_units ?? []).map(unit => <li key={unit}>{t('researchUI.unlock', { unit: t(`units.${unit}`) })}</li>)}
          {(option.definition.unlock_buildings ?? []).map(building => <li key={`building-${building}`}>{t('buildingResearch.unlock', { building: t(`buildings.${building}`) })}</li>)}</ul>
        <ul>{Object.entries(option.definition.modifiers ?? {}).map(([key, bonus]) =>
          <li key={key}>{t(`researchModifiers.${key}`, { value: key === 'mission_speed_permille' ? new Intl.NumberFormat(i18n.language, { signDisplay: 'always' }).format(bonus / 10) : bonus / (key === 'insulation_centi' ? 100 : key.endsWith('_permille') ? 10 : 1) })}</li>)}</ul>
        <dl className="cost-list">{Object.entries(option.cost).map(([resource, amount]) =>
          <div key={resource}><dt>{t(`resourcesNames.${resource}`)}</dt><dd>{format(amount)}</dd></div>)}</dl>
        <p>{t('researchUI.work', { duration: duration(option.duration_us) })}</p>
        {option.blocked_reason && <p className="shortage">{t(`errors.${option.blocked_reason}`)}</p>}
        {option.status !== 'completed' && option.status !== 'active' && <button disabled={blocked || option.status !== 'available'}
          onClick={() => command.run(`/worlds/${city.world.id}/research`, { technology: option.technology, expected_revision: state.clock.revision })}>{t('researchUI.start')}</button>}
      </section>)}</div>
    </>}
  </main>;
}
