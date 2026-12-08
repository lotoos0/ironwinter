import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity, type MilitaryState } from '../api/client';
import type { components } from '../api/schema';
import { duration, ErrorNotice } from './common';
import { TravelEffects } from './TravelEffects';
import { Captivity } from './Captivity';
import type { GameCommand } from './useCommand';

type Roster = components['schemas']['CommandersView'];
type Officer = components['schemas']['CommanderView'];
const slots = ['armor', 'weapon', 'helmet', 'radio', 'medal', 'equipment'] as const;

function OfficerCard({ officer, data, armies, city, command, blocked }: {
  officer: Officer; data: Roster; armies: MilitaryState['armies']; city: City;
  command: GameCommand; blocked: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [assignment, setAssignment] = useState(officer.role === 'army' ? officer.target_id || '' : officer.role || '');
  const [items, setItems] = useState<Record<string, string>>({});
  const assignedArmy = armies.find(army => army.id === officer.target_id);
  const armyName = (army: MilitaryState['armies'][number]) => army.kind === 'garrison' ? t('militaryUI.garrison') : army.name;
  const unavailable = blocked || !officer.editable || officer.condition !== 'ready';
  const change = (body: Record<string, unknown>) => command.run(`/worlds/${city.world.id}/commanders/change`, {
    commander_id: officer.id, expected_revision: data.clock.revision, ...body,
  });
  const number = (value: number) => new Intl.NumberFormat(i18n.language).format(value);
  return <article className="panel commander-card">
    <h2>{t(`commanderNames.${officer.call_sign}`)}</h2>
    <p>{t(`commanderRarities.${officer.rarity}`)} · {t('commanderUI.level', { level: officer.level, xp: officer.experience })}</p>
    <p>{t(`commanderConditions.${officer.condition}`)}</p>
    <p>{t('commanderUI.currentRole', { role: officer.role === 'army'
      ? assignedArmy ? armyName(assignedArmy) : t('commanderUI.unassigned')
      : officer.role ? t(`commanderRoles.${officer.role}`) : t('commanderUI.unassigned') })}</p>
    {officer.condition !== 'ready' && <p>{t('commanderUI.recovery', {
      time: duration(Math.max(0, officer.unavailable_until_us - data.clock.game_us) / data.clock.speed),
    })}</p>}
    {!officer.editable && <p className="notice">{t('commanderUI.deployed')}</p>}
    <dl className="cost-list">{Object.entries(officer.attributes).map(([attribute, value]) =>
      <div key={attribute}><dt>{t(`commanderAttributes.${attribute}`)}</dt><dd>{value}</dd></div>)}</dl>
    {officer.army_attack_permille > 1000 && <p>{t('commanderUI.attack', { percent: number((officer.army_attack_permille - 1000) / 10) })}</p>}
    <TravelEffects effects={officer.travel_modifiers} heading={t('commanderUI.travelEffects')}/>
    {officer.civic_effects.industrial_output_permille > 0 && <p>{t('commanderUI.industryBonus', { percent: number(officer.civic_effects.industrial_output_permille / 10) })}</p>}
    {officer.civic_effects.research_speed_permille > 0 && <p>{t('commanderUI.researchBonus', { percent: number(officer.civic_effects.research_speed_permille / 10) })}</p>}
    <form onSubmit={event => {event.preventDefault(); void change({ action: 'assign',
      role: !assignment ? null : assignment === 'industry' || assignment === 'research' ? assignment : 'army',
      target_id: !assignment ? null : assignment === 'industry' || assignment === 'research' ? city.id : assignment });}}>
      <label>{t('commanderUI.assignment')}<select value={assignment} disabled={unavailable} onChange={event => setAssignment(event.target.value)}>
        <option value="">{t('commanderUI.unassigned')}</option>
        {(['industry', 'research'] as const).map(role => <option key={role} value={role}
          disabled={data.commanders.some(c => c.id !== officer.id && c.role === role)}>{t(`commanderRoles.${role}`)}</option>)}
        {armies.filter(a => a.status === 'stationed' || a.id === officer.target_id).map(army => <option key={army.id} value={army.id}
          disabled={army.status !== 'stationed' || data.commanders.some(c => c.id !== officer.id && c.role === 'army' && c.target_id === army.id)}>{armyName(army)}</option>)}
      </select></label>
      <button disabled={unavailable}>{t('commanderUI.assign')}</button>
    </form>
    <p>{t('commanderUI.points', { count: officer.skill_points })}</p>
    <div className="research-grid">{Object.entries(data.rules.skills).map(([name, skill]) => <section key={name}>
      <h3>{t(`commanderSkills.${name}`)}</h3>
      <p>{t('commanderUI.skillRank', { rank: officer.skills[name] || 0, max: skill.maximum_rank, level: skill.required_level })}</p>
      <p>{t('commanderUI.skillEffect', { attribute: t(`commanderAttributes.${skill.attribute}`), points: skill.points_per_rank })}</p>
      <button disabled={unavailable || officer.skill_points < 1 || officer.level < skill.required_level
        || (officer.skills[name] || 0) >= skill.maximum_rank} onClick={() => void change({ action: 'learn', skill: name })}>{t('commanderUI.learn')}</button>
    </section>)}</div>
    <h3>{t('commanderUI.equipment')}</h3>
    {slots.map(slot => <section key={slot}>
      <p>{t(`commanderSlots.${slot}`)}: {officer.equipment[slot] ? t(`commanderItems.${officer.equipment[slot]}`) : t('commanderUI.empty')}</p>
      <label>{t('commanderUI.chooseItem', { slot: t(`commanderSlots.${slot}`) })}<select value={items[slot] || ''}
        disabled={unavailable} onChange={event => setItems(old => ({...old, [slot]: event.target.value}))}>
        <option value="">{t('commanderUI.choose')}</option>
        {Object.entries(data.inventory).filter(([name, count]) => count > 0 && data.rules.equipment[name]?.slot === slot)
          .map(([name, count]) => <option key={name} value={name}>{t(`commanderItems.${name}`)} · {count}</option>)}
      </select></label>
      <button disabled={unavailable || !items[slot] || !data.inventory[items[slot]]}
        onClick={() => void change({ action: 'equip', item: items[slot] })}>{t('commanderUI.equip')}</button>{' '}
      <button className="secondary" disabled={unavailable || !officer.equipment[slot]}
        onClick={() => void change({ action: 'unequip', slot })}>{t('commanderUI.unequip')}</button>
    </section>)}
  </article>;
}

export function Commanders({ city, identity, command, stale, refreshing }: {
  city: City; identity: Identity; command: GameCommand; stale: boolean; refreshing: boolean;
}) {
  const { t, i18n } = useTranslation();
  const query = useQuery({queryKey: ['game', identity.email, 'commanders', city.world.id],
    queryFn: () => api.commanders(city.world.id), refetchInterval: 3000, retry: false});
  const military = useQuery({queryKey: ['game', identity.email, 'military', city.world.id],
    queryFn: () => api.military(city.world.id), refetchInterval: 5000, retry: false});
  const data = query.data;
  const blocked = stale || query.isError || military.isError || command.busy || !data || !military.data
    || city.catching_up || !!data?.catching_up;
  const format = (amount: number) => new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(amount / city.quantity_scale);
  return <div><h1>{t('commanderUI.title')}</h1><p>{t('commanderUI.explanation')}</p>
    <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
    <ErrorNotice error={military.error} retry={() => void military.refetch()}/>
    {query.isPending && <p role="status">{t('waiting')}</p>}
    {city.commander_capture_available && <Captivity city={city} identity={identity} command={command}
      blocked={blocked || refreshing || query.isFetching || military.isFetching}/>}
    {data && <>
      {data.catching_up && <p className="notice">{t('catchingUp')}</p>}
      <section className="panel"><h2>{t('commanderUI.availableResources')}</h2><dl className="cost-list">
        {Object.entries(data.balances).map(([r, value]) => <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(value)}</dd></div>)}
      </dl></section>
      {data.rules.civic_rewards && <p className="notice">{t('commanderUI.civicExperience', { research: data.rules.civic_rewards.research_xp, crafting: data.rules.civic_rewards.crafting_xp })}</p>}
      <h2>{t('commanderUI.candidates')}</h2><p>{t('commanderUI.rotation', { time: duration(Math.max(0, data.rotation_ends_us - data.clock.game_us) / data.clock.speed) })}</p>
      <div className="research-grid">{data.candidates.map(candidate => <article className="panel commander-candidate" key={candidate.id}>
        <h3>{t(`commanderNames.${candidate.call_sign}`)}</h3><p>{t(`commanderRarities.${candidate.rarity}`)}</p>
        <dl className="cost-list">{Object.entries(candidate.attributes).map(([name, value]) => <div key={name}><dt>{t(`commanderAttributes.${name}`)}</dt><dd>{value}</dd></div>)}</dl>
        <p>{t('resourcesNames.credits')}: {format(candidate.credits_milli)}</p>
        <button disabled={blocked || candidate.recruited || data.commanders.length >= data.rules.roster_limit || data.balances.credits < candidate.credits_milli}
          onClick={() => void command.run(`/worlds/${city.world.id}/commanders/acquire`, { candidate_id: candidate.id, expected_revision: data.clock.revision })}>{t(candidate.recruited ? 'commanderUI.recruited' : 'commanderUI.acquire')}</button>
      </article>)}</div>
      {(data.special_candidates || []).length > 0 && <section>
        <h2>{t('specialCommanderUI.title')}</h2><p>{t('specialCommanderUI.explanation')}</p>
        <div className="research-grid">{data.special_candidates!.map(candidate => {
          const requirements = data.rules.special_commanders![candidate.call_sign];
          return <article className="panel special-candidate" key={candidate.id}>
            <h3>{t(`commanderNames.${candidate.call_sign}`)}</h3><p>{t(`commanderRarities.${candidate.rarity}`)}</p>
            <p>{t(`specialCommanderStories.${candidate.call_sign}`)}</p>
            <dl className="cost-list">{Object.entries(candidate.attributes).map(([name, value]) =>
              <div key={name}><dt>{t(`commanderAttributes.${name}`)}</dt><dd>{value}</dd></div>)}</dl>
            <p>{t('specialCommanderUI.expeditions', { done: data.returned_expedition_kinds?.length || 0, required: requirements.expedition_kinds })}</p>
            {!!data.returned_expedition_kinds?.length && <ul>{data.returned_expedition_kinds.map(kind => <li key={kind}>{t(`npcKinds.${kind}`)}</li>)}</ul>}
            <p>{t('researchUI.prerequisites')}</p><ul>{requirements.technologies.map(technology => <li key={technology}>
              {t(`technologies.${technology}`)} · {t(data.researched.includes(technology) ? 'specialCommanderUI.completed' : 'specialCommanderUI.required')}
            </li>)}</ul>
            <p>{t('resourcesNames.credits')}: {format(candidate.credits_milli)}</p>
            <p>{t(candidate.recruited ? 'commanderUI.recruited' : candidate.unlocked ? 'specialCommanderUI.unlocked' : 'specialCommanderUI.locked')}</p>
            <button disabled={blocked || !candidate.unlocked || candidate.recruited || data.commanders.length >= data.rules.roster_limit || data.balances.credits < candidate.credits_milli}
              onClick={() => void command.run(`/worlds/${city.world.id}/commanders/acquire`, { candidate_id: candidate.id, expected_revision: data.clock.revision })}>{t('commanderUI.acquire')}</button>
          </article>;
        })}</div>
      </section>}
      <h2>{t('commanderUI.roster', { count: data.commanders.length, max: data.rules.roster_limit })}</h2>
      {!data.commanders.length && <p>{t('commanderUI.noCommanders')}</p>}
      {data.commanders.map(officer => <OfficerCard key={officer.id} officer={officer} data={data} armies={military.data?.armies || []} city={city} command={command} blocked={blocked}/>)}
      {Object.keys(data.rules.expedition_loot || {}).length > 0 && <section className="panel">
        <h2>{t('equipmentUI.lootTitle')}</h2><p>{t('equipmentUI.lootExplanation')}</p>
        {Object.entries(data.rules.expedition_loot || {}).map(([kind, drops]) => <section key={kind}>
          <h3>{t(`npcKinds.${kind}`)}</h3><ul>{drops.map((drop, index) => <li key={index}>{t('equipmentUI.drop', {
            item: t(`commanderItems.${drop.item}`), quantity: drop.quantity, chance: drop.chance_permille / 10, stage: drop.minimum_stage,
          })}</li>)}</ul>
        </section>)}
      </section>}
      <h2>{t('commanderUI.crafting')}</h2><p>{t('commanderUI.craftingExplanation')}</p>
      {!data.crafting_available && <p className="notice">{t('commanderUI.workshopRequired')}</p>}
      <div className="research-grid">{Object.entries(data.rules.equipment).map(([name, item]) => <section className="panel" key={name}>
        <h3>{t(`commanderItems.${name}`)}</h3><p>{t(`commanderSlots.${item.slot}`)} · {t(`commanderRarities.${item.rarity}`)}</p>
        <p>{t('equipmentUI.bulk', { bulk: format(item.cargo_milli || city.quantity_scale) })}</p>
        <p>{t('commanderUI.inStock', { count: data.inventory[name] || 0 })}</p>
        <ul>{Object.entries(item.attributes).map(([attribute, value]) => <li key={attribute}>{t(`commanderAttributes.${attribute}`)} +{value}</li>)}</ul>
        <dl className="cost-list">{Object.entries(item.cost).map(([r, amount]) => <div key={r}><dt>{t(`resourcesNames.${r}`)}</dt><dd>{format(amount * city.quantity_scale)}</dd></div>)}</dl>
        {item.technology && <p>{t('researchUI.prerequisites')}: {t(`technologies.${item.technology}`)}</p>}
        {item.technology && !data.researched.includes(item.technology) && <p className="notice">{t('equipmentUI.researchRequired')}</p>}
        <button disabled={blocked || !!(item.technology && !data.researched.includes(item.technology)) || !data.crafting_available || (data.inventory[name] || 0) >= 10000
          || Object.entries(item.cost).some(([r, amount]) => (data.balances[r] || 0) < amount * city.quantity_scale)}
          onClick={() => void command.run(`/worlds/${city.world.id}/equipment/craft`, { item: name, expected_revision: data.clock.revision })}>{t('commanderUI.craft')}</button>
      </section>)}</div>
    </>}
  </div>;
}
