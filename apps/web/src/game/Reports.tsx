import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type BattleDetail, type Identity } from '../api/client';
import { ErrorNotice, gameDate, Pagination } from './common';
import { CoalitionReport } from './CoalitionReport';

export function Reports({ worldId, identity, initialId }: { worldId: string; identity: Identity; initialId: string | null }) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(initialId);
  const reports = useQuery({ queryKey: ['game', identity.email, 'reports', worldId, offset],
    queryFn: () => api.reports(worldId, offset), refetchInterval: 10000 });
  return <section><p className="eyebrow">{t('battleUI.privateReports')}</p><h1>{t('battleUI.title')}</h1>
    <ErrorNotice error={reports.error} retry={() => void reports.refetch()}/>
    {reports.isPending && <p role="status">{t('waiting')}</p>}
    {reports.data?.length === 0 && <p className="notice">{t('battleUI.empty')}</p>}
    <div className="report-list">{reports.data?.map(report => <button className="secondary report-card" key={report.id}
      aria-pressed={report.id === selected} onClick={() => setSelected(report.id)}>
      <strong>{report.army_kind === 'garrison' ? t('militaryUI.garrison') : report.army_name}</strong>
      <span>{gameDate(report.game_us, i18n.language)} · {t(`battleReasons.${report.reason}`)}</span>
      <span>{t('battleUI.summaryLosses', { units: report.units_lost, people: report.population_lost })}</span>
    </button>)}</div>
    {reports.data && <Pagination offset={offset} count={reports.data.length} size={25} onChange={setOffset}/>}
    {selected && <ReportDetail key={selected} worldId={worldId} battleId={selected} identity={identity}/>}
  </section>;
}

function ReportDetail({ worldId, battleId, identity }: { worldId: string; battleId: string; identity: Identity }) {
  const { t, i18n } = useTranslation();
  const report = useQuery({ queryKey: ['game', identity.email, 'report', worldId, battleId],
    queryFn: () => api.report(worldId, battleId), staleTime: Infinity, retry: false });
  const replay = useQuery({ queryKey: ['game', identity.email, 'battle-replay', worldId, battleId],
    queryFn: () => api.replay(worldId, battleId), enabled: false, retry: false });
  if (report.isPending) return <p role="status">{t('waiting')}</p>;
  if (!report.data) return <ErrorNotice error={report.error} retry={() => void report.refetch()}/>;
  const data = report.data;
  if ('version' in data) return <CoalitionReport data={data} replay={replay.data} replayError={replay.error}
    replayPending={replay.isFetching} verify={() => void replay.refetch()}/>;
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount);
  const won = data.winner === data.source_side;
  const unitName = (unit: string) => t(data.profiles[unit]?.unit_class === 'structure' ? `buildings.${unit}` : `units.${unit}`);
  return <article className="panel battle-report" aria-labelledby="battle-detail-heading"><div className="section-heading">
    <h2 id="battle-detail-heading">{t(data.winner === 'draw' ? 'battleUI.draw' : won ? 'battleUI.victory' : 'battleUI.defeat')}</h2>
    <time>{gameDate(data.game_us, i18n.language)}</time></div>
    <p>{data.city_name} · {t(`terrainNames.${data.environment.terrain}`)} · {data.environment.temperature} °C</p>
    <p className="notice">{t(`battleReasons.${data.reason}`)}</p>
    {data.kind === 'development' && <p>{t('battleUI.developmentReport')}</p>}
    {(data.kind === 'pve' || data.kind === 'raid') && <p>{t('expeditionUI.battleContext', { site: t(`npcKinds.${data.effects.npc_kind}`), stage: data.effects.npc_stage })}</p>}
    <div className="battle-forces">{(['attacker', 'defender'] as const).map(side => {
      const initial = side === 'attacker' ? data.attacker_initial : data.defender_initial;
      const survivors = side === 'attacker' ? data.attacker_survivors : data.defender_survivors;
      const recon = side === 'attacker' ? data.attacker_recon : data.defender_recon;
      return <section key={side}><h3>{t(`battleSides.${side}`)} · {t(side === data.source_side ? 'battleUI.yourArmy' : data.kind === 'pvp' ? 'battleUI.playerOpponent' : data.kind === 'pve' || data.kind === 'raid' ? 'expeditionUI.opponent' : 'battleUI.opponent')}</h3>
        <p className="muted">{t('battleUI.initialModifiers', { morale: format(initial.morale / 10), supply: format(initial.supply_permille / 10), recon: format(recon) })}</p>
        {initial.stacks.length === 0 ? <p className="notice">{t('battleUI.emptyForce')}</p> : <div className="table-scroll"><table><thead><tr><th>{t('militaryUI.unit')}</th><th>{t('battleUI.initial')}</th><th>{t('battleUI.surviving')}</th><th>{t('battleUI.carriedDamage')}</th></tr></thead>
          <tbody>{initial.stacks.map(stack => { const remaining = survivors.find(item => item.identifier === stack.identifier)!;
            return <tr key={stack.identifier}><td>{unitName(stack.unit)}</td><td>{format(stack.count)}</td><td>{format(remaining.count)}</td><td>{format(remaining.wound_milli / 1000)}</td></tr>;
          })}</tbody></table></div>}</section>;
    })}</div>
    {Object.values(data.profiles).some(profile => profile.unit_class === 'structure') && <p className="muted">{t('battleUI.defenseEquivalent')}</p>}
    <h3>{t('battleUI.effects')}</h3><p>{t('battleUI.populationEffect', { before: data.effects.population_before, after: data.effects.population_after, lost: data.effects.population_lost })}</p>
    {data.effects.commander && <section className="notice"><h3>{t('commanderUI.battleRecord')}</h3>
      <p>{t(`commanderNames.${data.effects.commander.call_sign}`)} · {t('commanderUI.attack', { percent: format((data.effects.commander.attack_permille - 1000) / 10) })}</p>
      <p>{t('commanderUI.battleProgress', { xp: data.effects.commander.experience_gained, before: data.effects.commander.level_before, after: data.effects.commander.level_after })}</p>
      <p>{t(`commanderConditions.${data.effects.commander.condition}`)}</p>
    </section>}
    {Object.keys(data.effects.equipment_collected || {}).length > 0 && <section>
      <h3>{t('equipmentUI.collectedItems')}</h3><p>{t('equipmentUI.battleExplanation')}</p>
      <ul>{Object.entries(data.effects.equipment_collected || {}).map(([item, count]) => <li key={item}>{t(`commanderItems.${item}`)}: {count}</li>)}</ul>
    </section>}
    {data.effects.boss_reward_pending && <p className="notice">{t('bossUI.awarded')}</p>}
    {Object.keys(data.effects.resources_lost_milli || {}).length > 0 && <><h3>{t(data.field_encounter ? 'interceptionUI.cargoLost' : 'raidUI.losses')}</h3><ul>
      {Object.entries(data.effects.resources_lost_milli || {}).map(([resource,amount]) => <li key={resource}>{t(`resourcesNames.${resource}`)}: {format(amount / 1000)}</li>)}</ul></>}
    {Object.keys(data.effects.loot_collected_milli || {}).length > 0 && <><h3>{t('expeditionUI.carriedLoot')}</h3><p className="muted">{t('expeditionUI.lootExplanation')}</p>
      <ul>{Object.entries(data.effects.loot_collected_milli || {}).map(([resource,amount]) => <li key={resource}>{t(`resourcesNames.${resource}`)}: {format(amount / 1000)}</li>)}</ul></>}
    {data.effects.buildings.length > 0 && <ul>{data.effects.buildings.map(change => <li key={change.plot}>{t('selectedPlot', { number: change.plot + 1 })} · {t(`buildings.${change.building}`)}: {change.before / 10}% → {change.after / 10}%</li>)}</ul>}
    <h3>{t('battleUI.rounds')}</h3><p className="muted">{t('battleUI.simultaneousExplanation')}</p>
    {data.round_details.length === 0 && <p>{t('battleUI.noRounds')}</p>}
    {data.round_details.map((round, index) => <RoundDetails key={index} round={round} report={data}/>)}
    <details className="battle-verification"><summary>{t('battleUI.verification')}</summary><dl>
      <dt>{t('battleUI.seed')}</dt><dd>{data.seed}</dd><dt>{t('battleUI.catalogHash')}</dt><dd>{data.catalog_id}</dd>
      <dt>{t('battleUI.combatHash')}</dt><dd>{data.military_content_hash}</dd></dl>
      <button className="secondary" disabled={replay.isFetching} onClick={() => void replay.refetch()}>{t(replay.isFetching ? 'waiting' : 'battleUI.replay')}</button>
      <ErrorNotice error={replay.error} retry={() => void replay.refetch()}/>
      {replay.data && <p role="status" className={replay.data.matches ? '' : 'shortage'}>{t(replay.data.matches ? 'battleUI.replayMatched' : 'battleUI.replayMismatch')}</p>}
    </details>
  </article>;
}

function RoundDetails({ round, report }: { round: BattleDetail['round_details'][number]; report: BattleDetail }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const stacks = [...report.attacker_initial.stacks, ...report.defender_initial.stacks];
  const name = (identifier: string) => { const unit = stacks.find(stack => stack.identifier === identifier)!.unit;
    return t(report.profiles[unit].unit_class === 'structure' ? `buildings.${unit}` : `units.${unit}`); };
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount);
  const modifiers = ['counter', 'terrain', 'cover', 'weather', 'supply', 'commander', 'armor', 'variance', 'recon', 'faction'] as const;
  return <details className="battle-round" onToggle={event => setOpen(event.currentTarget.open)}><summary>
    {t(round.phase === 'ranged' ? 'battleUI.rangedPhase' : 'battleUI.mainRound', { number: round.number })} · {t('battleUI.roundMorale', { attacker: format(round.attacker_morale / 10), defender: format(round.defender_morale / 10) })}
  </summary>{open && <>{(['attacker', 'defender'] as const).map(side => {
    const losses = side === 'attacker' ? round.attacker_losses : round.defender_losses;
    const hits = side === 'attacker' ? round.attacker_hits : round.defender_hits;
    return <section key={side}><h4>{t(`battleSides.${side}`)}</h4>
      <p>{t('battleUI.losses')}: {Object.entries(losses).filter(([, value]) => value > 0).map(([id, value]) => `${name(id)} ×${value}`).join(' · ') || t('battleUI.noLosses')}</p>
      {hits.length > 0 && <div className="table-scroll"><table><thead><tr><th>{t('battleUI.firingUnit')}</th><th>{t('battleUI.target')}</th><th>{t('battleUI.damage')}</th><th>{t('battleUI.attackStat')}</th>
        {modifiers.map(modifier => <th key={modifier}>{t(`battleModifiers.${modifier}`)}</th>)}</tr></thead>
        <tbody>{hits.map((hit, index) => <tr key={index}><td>{name(hit.attacker)}</td><td>{name(hit.target)}</td><td>{format(hit.damage_milli / 1000)}</td><td>{hit.attack_stat}</td>
          {modifiers.map(modifier => <td key={modifier}>×{format((hit[modifier] ?? 1000) / 1000)}</td>)}</tr>)}</tbody></table></div>}
    </section>;
  })}</>}</details>;
}
