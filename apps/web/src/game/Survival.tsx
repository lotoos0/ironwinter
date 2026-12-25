import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { City } from '../api/client';
import type { components } from '../api/schema';
import type { GameCommand } from './useCommand';
import { duration, gameDate } from './common';

type Rules = components['schemas']['SurvivalCommand'];

export function Survival({ city, command, blocked }: { city: City; command: GameCommand; blocked: boolean }) {
  const { t, i18n } = useTranslation();
  const [editing, setEditing] = useState(false);
  const survival = city.survival;
  if (!survival) return null;
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  return <section className="panel survival" aria-labelledby="survival-heading">
    <div className="section-heading"><h2 id="survival-heading" tabIndex={-1}>{t('survivalUI.title')}</h2>
      <span className={survival.emergency ? 'shortage' : 'muted'}>{t(survival.emergency ? 'survivalUI.emergency' : 'survivalUI.normal')}</span></div>
    <div className="survival-metrics">
      <div><span>{t('survivalUI.weather')}</span><strong>{survival.temperature} °C</strong><small>{t(`weatherNames.${survival.weather}`)}</small></div>
      <div><span>{t('survivalUI.coreHeat')}</span><strong>{(survival.core_temperature_centi / 100).toFixed(1)} °C</strong><small>{t('survivalUI.refugeExplanation')}</small></div>
      <div><span>{t('survivalUI.power')}</span><strong>{survival.power_available} / {survival.power_demand}</strong><small>{t('survivalUI.supplyDemand')}</small></div>
      <div><span>{t('survivalUI.moraleStability')}</span><strong>{survival.morale / 10}% / {survival.stability / 10}%</strong><small>{t('survivalUI.region', { number: survival.region + 1 })}</small></div>
    </div>
    <p>{t('survivalUI.activeRules', { requested: survival.setting, effective: survival.effective_setting, hours: survival.reserve_hours })}</p>
    {survival.emergency && <p className="notice">{t('survivalUI.automationExplanation')}</p>}
    <div className="forecast-grid" aria-label={t('survivalUI.forecast')}>{survival.forecast.map(item => <div key={item.game_us}>
      <time>{gameDate(item.game_us, i18n.language)}</time><strong>{item.low} … {item.high} °C</strong></div>)}</div>
    <p className="muted">{t('survivalUI.forecastExplanation')}</p>
    <div className="table-scroll"><table><caption>{t('survivalUI.rateExplanation')}</caption><thead><tr>
      <th>{t('resource')}</th><th>{t('survivalUI.gross')}</th><th>{t('survivalUI.consumed')}</th><th>{t('survivalUI.net')}</th>
      <th>{t('survivalUI.reserved')}</th><th>{t('survivalUI.total')}</th><th>{t('survivalUI.depletion')}</th>
    </tr></thead><tbody>{Object.entries(survival.resources).map(([resource, flow]) => <tr key={resource}>
      <td>{t(`resourcesNames.${resource}`)}</td><td>{format(flow.gross_per_hour)}</td><td>{format(flow.consumed_per_hour)}</td>
      <td className={flow.net_per_hour < 0 ? 'shortage' : ''}>{flow.net_per_hour > 0 ? '+' : ''}{format(flow.net_per_hour)}</td>
      <td>{format(flow.reserved)}</td><td>{format(flow.total)}</td><td>{flow.depletion_us === null ? '—' : duration(flow.depletion_us / city.clock.speed)}</td>
    </tr>)}</tbody></table></div>
    <p className="muted">{t('survivalUI.reservationExplanation')}</p>
    <div className="sector-summary">{survival.priorities.map(sector => <span key={sector}>{t(`sectors.${sector}`)}: <strong>{survival.sector_workers[sector]}</strong></span>)}</div>
    <button className="secondary" disabled={blocked} aria-expanded={editing} onClick={() => setEditing(value => !value)}>{t('survivalUI.configure')}</button>
    {editing && <SurvivalEditor city={city} command={command} blocked={blocked} onSaved={() => setEditing(false)}/>}
  </section>;
}

function SurvivalEditor({ city, command, blocked, onSaved }: { city: City; command: GameCommand; blocked: boolean; onSaved: () => void }) {
  const { t } = useTranslation();
  const current = city.survival!;
  const [setting, setSetting] = useState(current.setting);
  const [automation, setAutomation] = useState(current.automation);
  const [hours, setHours] = useState(current.reserve_hours);
  const [priorities, setPriorities] = useState(current.priorities as Rules['priorities']);
  const level = city.plots.find(plot => plot.building === 'generator')!.level;
  function move(index: number, delta: number) {
    const next = [...priorities];
    [next[index], next[index + delta]] = [next[index + delta], next[index]];
    setPriorities(next);
  }
  return <form className="survival-editor" onSubmit={event => {
    event.preventDefault();
    const body: Rules = { setting, automation, reserve_hours: hours, priorities, expected_revision: city.clock.revision };
    command.run(`/worlds/${city.world.id}/city/survival`, body, onSaved);
  }}>
    <div className="survival-fields"><label>{t('survivalUI.generatorSetting')}<select value={setting} onChange={event => setSetting(Number(event.target.value))}>
      {Array.from({ length: Math.min(5, level) }, (_, index) => index + 1).map(number => <option key={number} value={number}>{number}</option>)}</select></label>
      <label>{t('survivalUI.reserveHours')}<input type="number" min={1} max={72} step={1} required value={hours} onChange={event => setHours(Number(event.target.value))}/></label>
      <label className="checkbox-label"><input type="checkbox" checked={automation} onChange={event => setAutomation(event.target.checked)}/>{t('survivalUI.automation')}</label></div>
    {!automation && <p className="notice">{t('survivalUI.manualExplanation')}</p>}
    <h3>{t('survivalUI.priorities')}</h3><p>{t('survivalUI.priorityExplanation')}</p>
    <ol className="priority-list">{priorities.map((sector, index) => <li key={sector}><span>{t(`sectors.${sector}`)}</span><div>
      <button type="button" className="secondary" disabled={blocked || index === 0} aria-label={t('survivalUI.moveUp', { sector: t(`sectors.${sector}`) })} onClick={() => move(index, -1)}>↑</button>
      <button type="button" className="secondary" disabled={blocked || index === priorities.length - 1} aria-label={t('survivalUI.moveDown', { sector: t(`sectors.${sector}`) })} onClick={() => move(index, 1)}>↓</button>
    </div></li>)}</ol><button disabled={blocked}>{t('survivalUI.save')}</button>
  </form>;
}
