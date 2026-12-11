import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { BattleReplay, CoalitionBattleDetail } from '../api/client';
import { ErrorNotice, gameDate } from './common';
import { coalitionStatus } from './coalitionStatus';
import { coalitionName } from './coalitionNames';

type Report = CoalitionBattleDetail;

export function CoalitionReport({ data, replay, replayError, replayPending, verify }: {
  data: Report; replay?: BattleReplay; replayError: Error | null; replayPending: boolean; verify: () => void;
}) {
  const { t, i18n } = useTranslation();
  const format = (n: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(n);
  const unitName = (unit: string) => t(data.profiles[unit].unit_class === 'structure' ? `buildings.${unit}` : `units.${unit}`);
  const effects = data.effects;
  return <article className="panel battle-report" aria-labelledby="battle-detail-heading">
    <div className="section-heading"><h2 id="battle-detail-heading">{t(data.winner === 'draw' ? 'battleUI.draw'
      : data.winner === data.source_side ? 'battleUI.victory' : 'battleUI.defeat')}</h2>
      <time>{gameDate(data.game_us, i18n.language)}</time></div>
    <p>{data.city_name} · {t(`terrainNames.${data.environment.terrain}`)} · {data.environment.temperature} °C</p>
    <p className="notice">{t(`battleReasons.${data.reason}`)}</p>
    {data.kind === 'raid' && effects.npc_kind && <p>{t('expeditionUI.battleContext', {
      site: t(`npcKinds.${effects.npc_kind}`), stage: effects.npc_stage })}</p>}
    <div className="battle-forces">{(['attacker', 'defender'] as const).map(side => <section key={side}>
      <h3>{t(`battleSides.${side}`)}</h3>
      <p className="muted">{t('battleUI.coalitionRecon', { recon: format(side === 'attacker' ? data.attacker_recon : data.defender_recon) })}</p>
      {(side === 'attacker' ? data.attackers : data.defenders).map(formation => {
        const initial = formation.initial.side;
        const id = formation.initial.army_id;
        return <section key={id}><h4>{coalitionName(data, id, key => t(key))}</h4>
          {id === data.army_id && <p>{t('battleUI.yourArmy')}</p>}
          <p>{t('battleUI.formationModifiers', { morale: format(initial.morale / 10), supply: format(initial.supply_permille / 10) })}</p>
          <p>{t('battleUI.formationState', { morale: format(formation.morale / 10), state: t(coalitionStatus(
            initial.stacks.reduce((sum, s) => sum + s.count, 0), formation.survivors.reduce((sum, s) => sum + s.count, 0), formation.withdrawn)) })}</p>
          <p>{t('battleUI.creditedDamage', { damage: format(formation.damage_dealt_milli / 1000) })}</p>
          {initial.stacks.length > 0 && <div className="table-scroll"><table><thead><tr><th>{t('militaryUI.unit')}</th><th>{t('battleUI.initial')}</th>
            <th>{t('battleUI.surviving')}</th><th>{t('battleUI.carriedDamage')}</th></tr></thead><tbody>
            {initial.stacks.map(stack => { const survivor = formation.survivors.find(s => s.identifier === stack.identifier)!;
              return <tr key={stack.identifier}><td>{unitName(stack.unit)}</td><td>{format(stack.count)}</td>
                <td>{format(survivor.count)}</td><td>{format(survivor.wound_milli / 1000)}</td></tr>; })}
          </tbody></table></div>}</section>;
      })}</section>)}</div>
    {Object.values(data.profiles).some(profile => profile.unit_class === 'structure') && <p className="muted">{t('battleUI.defenseEquivalent')}</p>}
    <h3>{t('battleUI.ownEffects')}</h3>
    <p>{t('battleUI.populationEffect', { before: effects.population_before, after: effects.population_after, lost: effects.population_lost })}</p>
    <p>{t('battleUI.creditedDamage', { damage: format(effects.damage_dealt_milli / 1000) })}</p>
    <ul>{Object.entries(effects.units_lost).map(([unit, count]) => <li key={unit}>{unitName(unit)}: {format(count)}</li>)}</ul>
    {effects.commander && <section className="notice"><h3>{t('commanderUI.battleRecord')}</h3>
      <p>{t(`commanderNames.${effects.commander.call_sign}`)} · {t('commanderUI.attack', { percent: format((effects.commander.attack_permille - 1000) / 10) })}</p>
      <p>{t('commanderUI.battleProgress', { xp: effects.commander.experience_gained, before: effects.commander.level_before, after: effects.commander.level_after })}</p>
      <p>{t(`commanderConditions.${effects.commander.condition}`)}</p></section>}
    {effects.buildings.length > 0 && <ul>{effects.buildings.map(change => <li key={change.plot}>
      {t('selectedPlot', { number: change.plot + 1 })} · {t(`buildings.${change.building}`)}: {change.before / 10}% → {change.after / 10}%</li>)}</ul>}
    {Object.keys(effects.resources_lost_milli ?? {}).length > 0 && <><h3>{t('raidUI.losses')}</h3><ul>
      {Object.entries(effects.resources_lost_milli ?? {}).map(([resource, amount]) => <li key={resource}>{t(`resourcesNames.${resource}`)}: {format(amount / 1000)}</li>)}</ul></>}
    {Object.keys(effects.loot_collected_milli ?? {}).length > 0 && <><h3>{t('expeditionUI.carriedLoot')}</h3><ul>
      {Object.entries(effects.loot_collected_milli ?? {}).map(([resource, amount]) => <li key={resource}>{t(`resourcesNames.${resource}`)}: {format(amount / 1000)}</li>)}</ul></>}
    <h3>{t('battleUI.rounds')}</h3><p className="muted">{t('battleUI.simultaneousExplanation')}</p>
    {data.round_details.length === 0 && <p>{t('battleUI.noRounds')}</p>}
    {data.round_details.map((round, index) => <CoalitionRound key={index} round={round} index={index} report={data}/>)}
    <details className="battle-verification"><summary>{t('battleUI.verification')}</summary><dl>
      <dt>{t('battleUI.seed')}</dt><dd>{data.seed}</dd><dt>{t('battleUI.catalogHash')}</dt><dd>{data.catalog_id}</dd>
      <dt>{t('battleUI.combatHash')}</dt><dd>{data.military_content_hash}</dd></dl>
      <button className="secondary" disabled={replayPending} onClick={verify}>{t(replayPending ? 'waiting' : 'battleUI.replay')}</button>
      <ErrorNotice error={replayError} retry={verify}/>
      {replay && <p role="status" className={replay.matches ? '' : 'shortage'}>{t(replay.matches ? 'battleUI.replayMatched' : 'battleUI.replayMismatch')}</p>}
    </details></article>;
}

function CoalitionRound({ round, report, index }: { round: Report['round_details'][number]; report: Report; index: number }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const formations = [...report.attackers, ...report.defenders];
  const armyName = (id: string) => coalitionName(report, id, key => t(key));
  const initialCounts = new Map(formations.map(f => [f.initial.army_id,
    f.initial.side.stacks.reduce((sum, s) => sum + s.count, 0)]));
  const remainingCounts = new Map(initialCounts);
  for (const prior of report.round_details.slice(0, index + 1)) for (const state of [...prior.attackers, ...prior.defenders]) {
    remainingCounts.set(state.army_id, remainingCounts.get(state.army_id)! - Object.values(state.losses).reduce((sum, n) => sum + n, 0));
  }
  const status = (id: string, withdrawn: boolean) => t(coalitionStatus(initialCounts.get(id)!, remainingCounts.get(id)!, withdrawn));
  const name = (id: string) => {
    for (const f of formations) for (const stack of f.initial.side.stacks) {
      if (`${f.initial.army_id}:${stack.identifier}` === id) return `${armyName(f.initial.army_id)} · ${t(report.profiles[stack.unit].unit_class === 'structure' ? `buildings.${stack.unit}` : `units.${stack.unit}`)}`;
    }
    return id;
  };
  const format = (n: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(n);
  const modifiers = ['counter', 'terrain', 'cover', 'weather', 'supply', 'commander', 'armor', 'variance', 'recon', 'faction'] as const;
  return <details className="battle-round" onToggle={event => setOpen(event.currentTarget.open)}><summary>
    {t(round.phase === 'ranged' ? 'battleUI.rangedPhase' : 'battleUI.mainRound', { number: round.number })}</summary>
    {open && (['attacker', 'defender'] as const).map(side => <section key={side}><h4>{t(`battleSides.${side}`)}</h4>
      {(side === 'attacker' ? round.attackers : round.defenders).map(state => <section key={state.army_id}>
        <h5>{armyName(state.army_id)}</h5><p>{t('battleUI.formationState', { morale: format(state.morale / 10), state: status(state.army_id, state.withdrawn) })}</p>
        <p>{t('battleUI.losses')}: {Object.entries(state.losses).filter(([, count]) => count > 0).map(([id, count]) => `${name(`${state.army_id}:${id}`)} ×${count}`).join(' · ') || t('battleUI.noLosses')}</p>
      </section>)}
      <ul>{Object.entries(side === 'attacker' ? round.attacker_damage_credit : round.defender_damage_credit).map(([id, damage]) =>
        <li key={id}>{name(id)} · {t('battleUI.creditedDamage', { damage: format(damage / 1000) })}</li>)}</ul>
      <div className="table-scroll"><table><thead><tr><th>{t('battleUI.firingUnit')}</th><th>{t('battleUI.target')}</th>
        <th>{t('battleUI.damage')}</th><th>{t('battleUI.attackStat')}</th>{modifiers.map(mod => <th key={mod}>{t(`battleModifiers.${mod}`)}</th>)}</tr></thead><tbody>
        {(side === 'attacker' ? round.attacker_hits : round.defender_hits).map((hit, index) => <tr key={index}>
          <td>{name(hit.attacker)}</td><td>{name(hit.target)}</td><td>{format(hit.damage_milli / 1000)}</td><td>{hit.attack_stat}</td>
          {modifiers.map(mod => <td key={mod}>×{format((hit[mod] ?? 1000) / 1000)}</td>)}</tr>)}
      </tbody></table></div></section>)}
  </details>;
}
