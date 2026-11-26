import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import type { GameCommand } from './useCommand';
import { ErrorNotice } from './common';

type Scenario = components['schemas']['SkirmishCommand'];
const terrains: Scenario['terrain'][] = ['frozen_plains', 'iron_mountains', 'dead_cities', 'black_forest', 'frozen_lakes', 'thermal_valleys'];

export function Skirmish({ city, identity, command, onReport }: { city: City; identity: Identity; command: GameCommand; onReport: (id: string) => void }) {
  const { t } = useTranslation();
  const [armyId, setArmy] = useState('');
  const [side, setSide] = useState<'attacker' | 'defender'>('attacker');
  const [defenses, setDefenses] = useState(false);
  const [enemies, setEnemies] = useState([{ unit: 'frost_riflemen', count: 1 }]);
  const military = useQuery({ queryKey: ['game', identity.email, 'military', city.world.id], queryFn: () => api.military(city.world.id), refetchInterval: 5000 });
  const state = military.data;
  const army = state?.armies.find(item => item.id === armyId) || state?.armies[0];
  const included = defenses && army?.kind === 'garrison' && side === 'defender';
  const validEnemies = enemies.every(enemy => Number.isSafeInteger(enemy.count) && enemy.count > 0 && enemy.count <= 100000)
    && new Set(enemies.map(enemy => enemy.unit)).size === enemies.length && enemies.reduce((sum, enemy) => sum + enemy.count, 0) <= 100000;
  const blocked = command.busy || military.isError || !!state?.catching_up || !army || !validEnemies || (!army.units.length && !included);
  return <section className="panel"><h2>{t('battleUI.scenario')}</h2><p>{t('battleUI.scenarioExplanation')}</p>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {military.isPending && <p role="status">{t('waiting')}</p>}
    {state && army && <form onSubmit={event => {
      event.preventDefault(); const data = new FormData(event.currentTarget);
      if (!window.confirm(t('battleUI.confirm', { army: army.kind === 'garrison' ? t('militaryUI.garrison') : army.name }))) return;
      const seed = String(data.get('seed')).trim();
      const body: Scenario = { army_id: army.id, enemy_units: enemies, source_side: side, include_city_defenses: included,
        terrain: String(data.get('terrain')) as Scenario['terrain'], seed: seed ? Number(seed) : null,
        reason: String(data.get('reason')).trim(), confirm_losses: true, expected_revision: city.clock.revision };
      command.run(`/admin/worlds/${city.world.id}/skirmish`, body, result => onReport(String(result.result.battle_id)));
    }}><div className="scenario-fields"><label>{t('battleUI.sourceArmy')}<select value={army.id} onChange={event => setArmy(event.target.value)}>
      {state.armies.map(item => <option key={item.id} value={item.id}>{item.kind === 'garrison' ? t('militaryUI.garrison') : item.name}</option>)}</select></label>
      <label>{t('battleUI.sourceSide')}<select value={side} onChange={event => setSide(event.target.value as typeof side)}><option value="attacker">{t('battleSides.attacker')}</option><option value="defender">{t('battleSides.defender')}</option></select></label>
      <label>{t('battleUI.terrain')}<select name="terrain">{terrains.map(terrain => <option key={terrain} value={terrain}>{t(`terrainNames.${terrain}`)}</option>)}</select></label></div>
      <label className="checkbox-label"><input type="checkbox" checked={included} disabled={army.kind !== 'garrison' || side !== 'defender'} onChange={event => setDefenses(event.target.checked)}/>{t('battleUI.includeDefenses')}</label>
      <h3>{t('battleUI.enemyComposition')}</h3>{enemies.map((enemy, index) => <div className="enemy-row" key={index}>
        <label>{t('battleUI.enemyUnit', { number: index + 1 })}<select value={enemy.unit} onChange={event => setEnemies(values => values.map((item, i) => i === index ? { ...item, unit: event.target.value } : item))}>
          {state.catalog.map(option => <option key={option.unit} value={option.unit}>{t(`units.${option.unit}`)}</option>)}</select></label>
        <label>{t('militaryUI.count')}<input type="number" min={1} max={100000} step={1} required value={enemy.count} onChange={event => setEnemies(values => values.map((item, i) => i === index ? { ...item, count: Number(event.target.value) } : item))}/></label>
        <button className="secondary" type="button" disabled={command.busy || enemies.length === 1} onClick={() => setEnemies(values => values.filter((_, i) => i !== index))}>{t('battleUI.removeEnemy')}</button>
      </div>)}<button type="button" className="secondary" disabled={command.busy || enemies.length >= 8} onClick={() => setEnemies(values => [...values, { unit: state.catalog.find(option => !values.some(item => item.unit === option.unit))!.unit, count: 1 }])}>{t('battleUI.addEnemy')}</button>
      {!validEnemies && <p className="shortage">{t('battleUI.enemyLimits')}</p>}
      <label>{t('battleUI.optionalSeed')}<input name="seed" inputMode="numeric" type="number" min={0} max={Number.MAX_SAFE_INTEGER} step={1}/></label>
      <label>{t('auditReason')}<input name="reason" minLength={8} maxLength={300} required/></label>
      <p className="notice">{t('battleUI.realLosses')}</p><button disabled={blocked}>{t('battleUI.resolve')}</button>
    </form>}
  </section>;
}
