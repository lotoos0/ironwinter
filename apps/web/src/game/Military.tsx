import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity, type MilitaryState } from '../api/client';
import type { components } from '../api/schema';
import type { GameCommand } from './useCommand';
import { duration, ErrorNotice } from './common';

type ArmyState = components['schemas']['ArmyView'];

export function Military({ city, identity, command, stale }: { city: City; identity: Identity; command: GameCommand; stale: boolean }) {
  const { t } = useTranslation();
  const military = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), refetchInterval: 3000, retry: false });
  const blocked = command.busy || stale || military.isError || !!military.data?.catching_up;
  return <section><p className="eyebrow">{city.name} · {city.world.name} · ×{city.clock.speed}</p><h1>{t('militaryUI.title')}</h1>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {military.isPending && <p role="status">{t('waiting')}</p>}
    {military.data && <MilitaryContent city={city} state={military.data} command={command} blocked={blocked}/>}
  </section>;
}

function MilitaryContent({ city, state, command, blocked }: { city: City; state: MilitaryState; command: GameCommand; blocked: boolean }) {
  const { t, i18n } = useTranslation();
  const [unitId, setUnit] = useState('frost_riflemen');
  const [plotNumber, setPlot] = useState<number | null>(null);
  const [count, setCount] = useState(1);
  const selected = state.catalog.find(item => item.unit === unitId) || state.catalog[0];
  const definition = selected.definition;
  const plot = selected.eligible_plots.includes(plotNumber ?? -1) ? plotNumber! : selected.eligible_plots[0];
  const level = city.plots.find(item => item.number === plot)?.level || 1;
  const costs = Object.entries(definition.cost).map(([resource, amount]) => [resource, amount * count * state.quantity_scale] as const);
  const insufficient = costs.some(([resource, amount]) => state.balances[resource] < amount);
  const maximum = Math.min(1000, Math.floor(state.available_manpower / definition.manpower));
  const validCount = Number.isSafeInteger(count) && count >= 1 && count <= maximum;
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / state.quantity_scale);
  const active = state.training.filter(job => job.status === 'active');
  return <>
    <div className="military-metrics"><span>{t('militaryUI.mobilized')}: <strong>{state.mobilized}</strong></span>
      <span>{t('militaryUI.available')}: <strong>{state.available_manpower}</strong></span>
      <span>{t('militaryUI.readiness')}: <strong>{state.supply_permille / 10}%</strong></span>
      <span>{t('militaryUI.upkeep', { food: format(state.food_per_hour), fuel: format(state.fuel_per_hour) })}</span></div>
    <p className="muted">{t('militaryUI.manpowerExplanation')}</p>
    {state.supply_permille < 1000 && <p className="notice">{t('militaryUI.supplyShortage')}</p>}
    {state.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
    <div className="military-grid"><section className="panel"><h2>{t('militaryUI.recruit')}</h2>
      <form onSubmit={event => { event.preventDefault(); const body: components['schemas']['RecruitCommand'] = {
        unit: selected.unit, count, plot, expected_revision: state.clock.revision };
        command.run(`/worlds/${city.world.id}/military/recruit`, body);
      }}><label>{t('militaryUI.unit')}<select value={selected.unit} onChange={event => { setUnit(event.target.value); setPlot(null); setCount(1); }}>
        {state.catalog.map(item => <option key={item.unit} value={item.unit}>{t(`units.${item.unit}`)} · {t('militaryUI.tier', { tier: item.definition.tier })}</option>)}</select></label>
        <p>{t(`unitDescriptions.${selected.unit}`)}</p><p className="muted">{t(`militaryRoles.${definition.role}`)} · {t(`movementNames.${definition.movement}`)}</p>
        <div className="unit-stat-grid">{(['hp', 'soft_attack', 'hard_attack', 'air_attack', 'siege_attack', 'armor', 'penetration', 'speed', 'range', 'recon', 'frost_resistance', 'cargo'] as const).map(stat =>
          <div key={stat}><span>{t(`unitStats.${stat}`)}</span><strong>{definition[stat]}</strong></div>)}</div>
        <p>{t('militaryUI.unitUpkeep', { manpower: definition.manpower, workers: definition.training_workers,
          food: format(definition.food_per_hour), fuel: format(definition.fuel_per_hour) })}</p>
        <p>{t('militaryUI.prerequisites')}: {Object.entries(definition.requires).map(([building, required]) => `${t(`buildings.${building}`)} ${required}`).join(' · ')}</p>
        {!selected.research_unlocked && <p className="shortage">{t('errors.unit_research_locked')} {t(`technologies.${selected.research_requirement}`)}</p>}
        {!selected.faction_unlocked && <p className="shortage">{t('errors.unit_faction_locked')}</p>}
        {selected.eligible_plots.length === 0 ? <p className="notice">{t('militaryUI.noFacility')}</p> : <label>{t('militaryUI.facility')}<select value={plot} onChange={event => setPlot(Number(event.target.value))}>
          {selected.eligible_plots.map(number => <option key={number} value={number}>{t('selectedPlot', { number: number + 1 })} · {t(`buildings.${definition.facility}`)}</option>)}</select></label>}
        <label>{t('militaryUI.count')}<input type="number" min={1} max={Math.max(1, maximum)} step={1} required value={count} onChange={event => setCount(Number(event.target.value))}/></label>
        <dl className="cost-list">{costs.map(([resource, amount]) => <div key={resource}><dt>{t(`resourcesNames.${resource}`)}</dt><dd className={state.balances[resource] < amount ? 'shortage' : ''}>{format(amount)}</dd></div>)}</dl>
        <p>{t('militaryUI.batchWork', { duration: duration(definition.seconds * count * 1000000 / level), manpower: count * definition.manpower })}</p>
        <p className="muted">{t('militaryUI.trainingExplanation')}</p>
        {insufficient && <p className="shortage">{t('errors.insufficient_resources')}</p>}
        {!validCount && <p className="shortage">{t('errors.insufficient_manpower')}</p>}
        <button disabled={blocked || !selected.faction_unlocked || !selected.research_unlocked || plot === undefined || !validCount || insufficient}>{t('militaryUI.recruit')}</button>
      </form></section>
      <section className="panel"><h2>{t('militaryUI.training')}</h2>
        {active.length === 0 && <p>{t('militaryUI.noTraining')}</p>}
        {active.map(job => <article className="training-row" key={job.id}><h3>{t(`units.${job.unit}`)} ×{job.count}</h3>
          <p>{t('selectedPlot', { number: job.plot + 1 })}</p>
          {job.paused_reason ? <p className="shortage">{t(`pauseReasons.${job.paused_reason}`)}</p> : job.due_us === null ? <p>{t('militaryUI.noEstimate')}</p> : <p>{t('militaryUI.estimate', { duration: duration((job.due_us - state.clock.game_us) / state.clock.speed) })}</p>}
          <p className="muted">{t('militaryUI.remainingWork', { duration: duration(job.remaining_work_us) })}</p>
          <button className="secondary" disabled={blocked} onClick={() => command.run(`/worlds/${city.world.id}/jobs/${job.id}/cancel`, { expected_revision: state.clock.revision })}>{t('militaryUI.cancel')}</button>
        </article>)}<p className="muted">{t('refundExplanation', { percent: city.cancel_refund_percent })}</p>
        {state.training.some(job => job.status !== 'active') && <details><summary>{t('militaryUI.trainingHistory')}</summary>
          <ul>{state.training.filter(job => job.status !== 'active').map(job => <li key={job.id}>{t(`units.${job.unit}`)} ×{job.count} · {t(`jobStates.${job.status}`)}</li>)}</ul></details>}
      </section></div>
    <section className="panel"><h2>{t('militaryUI.createArmy')}</h2><form className="army-create" onSubmit={event => {
      event.preventDefault(); const form = event.currentTarget; const data = new FormData(form);
      command.run(`/worlds/${city.world.id}/armies`, { name: String(data.get('name')).trim(), expected_revision: state.clock.revision }, () => form.reset());
    }}><label>{t('militaryUI.armyName')}<input name="name" minLength={3} maxLength={64} required/></label>
      <button disabled={blocked || state.armies.filter(army => army.kind === 'field').length >= state.army_limit}>{t('militaryUI.createArmy')}</button></form><p className="muted">{t('militaryUI.armyLimit', { count: state.army_limit })}</p></section>
    <div className="army-grid">{state.armies.map(army => <ArmyCard key={army.id} army={army} state={state} city={city} command={command} blocked={blocked}/>)}</div>
  </>;
}

function ArmyCard({ army, state, city, command, blocked }: { army: ArmyState; state: MilitaryState; city: City; command: GameCommand; blocked: boolean }) {
  const { t } = useTranslation();
  const [selectedUnit, setUnit] = useState('');
  const [count, setCount] = useState(1);
  const stack = army.units.find(item => item.unit === selectedUnit) || army.units[0];
  const targets = state.armies.filter(other => other.id !== army.id && other.status === 'stationed');
  const armyName = (item: ArmyState) => item.kind === 'garrison' ? t('militaryUI.garrison') : item.name;
  const valid = stack && Number.isSafeInteger(count) && count >= 1 && count <= stack.count;
  return <section className="panel"><p className="eyebrow">{t(army.kind === 'garrison' ? 'militaryUI.garrison' : 'militaryUI.fieldArmy')}</p><h2>{armyName(army)}</h2>
    {army.status === 'deployed' && <p className="notice">{t('missionUI.deployed')}</p>}
    {army.units.length === 0 ? <p>{t(army.kind === 'garrison' ? 'militaryUI.emptyGarrison' : 'militaryUI.emptyArmy')}</p> : <><div className="table-scroll"><table><thead><tr><th>{t('militaryUI.unit')}</th><th>{t('militaryUI.count')}</th></tr></thead>
      <tbody>{army.units.map(item => <tr key={item.unit}><td>{t(`units.${item.unit}`)}</td><td>{item.count}</td></tr>)}</tbody></table></div>
      <form onSubmit={event => { event.preventDefault(); const data = new FormData(event.currentTarget);
        const body: components['schemas']['TransferUnits'] = { source_id: army.id, target_id: String(data.get('target')), unit: stack.unit, count, expected_revision: state.clock.revision };
        command.run(`/worlds/${city.world.id}/armies/transfer`, body, () => setCount(1));
      }}><label>{t('militaryUI.unit')}<select value={stack.unit} onChange={event => { setUnit(event.target.value); setCount(1); }}>{army.units.map(item => <option key={item.unit} value={item.unit}>{t(`units.${item.unit}`)}</option>)}</select></label>
        <label>{t('militaryUI.count')}<input type="number" min={1} max={stack.count} step={1} value={count} required onChange={event => setCount(Number(event.target.value))}/></label>
        {targets.length > 0 && <label>{t('militaryUI.targetArmy')}<select name="target">{targets.map(item => <option key={item.id} value={item.id}>{armyName(item)}</option>)}</select></label>}
        <button disabled={blocked || !valid || !targets.length || army.status !== 'stationed'}>{t('militaryUI.transfer')}</button>
        <p className="muted">{t('militaryUI.demobilizeExplanation')}</p><button type="button" className="secondary" disabled={blocked || !valid || army.status !== 'stationed'} onClick={() => {
          if (window.confirm(t('militaryUI.demobilizeConfirm', { count, unit: t(`units.${stack.unit}`) }))) {
            const body: components['schemas']['DemobilizeUnits'] = { army_id: army.id, unit: stack.unit, count, expected_revision: state.clock.revision };
            command.run(`/worlds/${city.world.id}/armies/demobilize`, body, () => setCount(1));
          }
        }}>{t('militaryUI.demobilize')}</button>
      </form></>}
  </section>;
}
