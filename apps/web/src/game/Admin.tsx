import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import type { GameCommand } from './useCommand';
import { ErrorNotice, Pagination } from './common';
import { parseQuantity } from './quantity';
import { Skirmish } from './Skirmish';
import { Moderation } from './Moderation';

export function Admin({ identity, command, city, onCreated, onReport }: {
  identity: Identity; command: GameCommand; city: City | undefined; onCreated: () => void; onReport: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [mode, setMode] = useState('development');
  const [ruleset, setRuleset] = useState('civic-progression-1');
  const audit = useQuery({ queryKey: ['game', identity.email, 'audit', offset],
    queryFn: () => api.audit(offset), refetchInterval: 10000 });
  const season = useQuery({ queryKey: ['game', identity.email, 'season', city?.world.id],
    queryFn: () => api.season(city!.world.id), enabled: city?.world.mode === 'development' || !!city?.alliance_available,
    refetchInterval: 5000 });
  const worker = useQuery({ queryKey: ['game', identity.email, 'worker-health'],
    queryFn: api.workerHealth, refetchInterval: 15000 });
  const lag = useQuery({ queryKey: ['game', identity.email, 'event-lag', city?.world.id],
    queryFn: () => api.worldEventLag(city!.world.id), enabled: !!city, refetchInterval: 15000 });
  return <section><p className="eyebrow">{t('operatorAccess')}</p><h1>{t('gameMaster')}</h1>
    <ErrorNotice error={worker.error} retry={() => void worker.refetch()}/>
    {worker.data && !worker.isError && <p className="notice">
      {t(`workerHealth.${worker.data.status}`, { seconds: worker.data.age_seconds })}
    </p>}
    {city && <ErrorNotice error={lag.error} retry={() => void lag.refetch()}/>}
    {city && lag.data && !lag.isError && <p className="notice">
      {lag.data.next_due_us === null
        ? t('workerHealth.noEvents', { world: city.world.name })
        : t('workerHealth.lag', { world: city.world.name, seconds: new Intl.NumberFormat(i18n.language, {
          maximumFractionDigits: 3,
        }).format(lag.data.lag_us / 1_000_000) })}
    </p>}
    <div className="admin-grid"><section className="panel"><h2>{t('createWorld')}</h2>
      <form onSubmit={event => {
        event.preventDefault(); const data = new FormData(event.currentTarget);
        const body: components['schemas']['CreateWorld'] = { name: String(data.get('name')).trim(),
          ruleset: String(data.get('ruleset')) as components['schemas']['CreateWorld']['ruleset'],
          speed: Number(data.get('speed')) as 1 | 5 | 10,
          mode: String(data.get('mode')) as 'public' | 'development', reason: String(data.get('reason')).trim(),
          seed: mode === 'development' ? String(data.get('seed')).trim() || null : null,
          manual_clock: mode === 'development' && data.has('manual_clock'),
          season_days: (mode === 'development' || ruleset === 'multiplayer-1') && data.get('season_days') ? Number(data.get('season_days')) : null };
        command.run('/admin/worlds', body, onCreated);
      }}><label>{t('worldName')}<input name="name" minLength={3} maxLength={64} required/></label>
        <label>{t('worldType')}<select name="mode" value={mode} onChange={event => {
          setMode(event.target.value);
          if (event.target.value === 'public' && (ruleset === 'support-1' || ruleset === 'alliance-1')) setRuleset('civic-progression-1');
        }}><option value="development">{t('worldMode.development')}</option><option value="public">{t('worldMode.public')}</option></select></label>
        <label>{t('serverSpeed')}<select name="speed" defaultValue="1">{[1, 5, 10].map(speed => <option key={speed} value={speed}>×{speed}</option>)}</select></label>
        <label>{t('militaryUI.ruleset')}<select name="ruleset" value={ruleset} onChange={event => setRuleset(event.target.value)}>
          <option value="multiplayer-1">{t('season.multiplayer')}</option>
          {mode === 'development' && <option value="alliance-1">{t('interceptionUI.alliancePreview')}</option>}
          {mode === 'development' && <option value="support-1">{t('interceptionUI.supportPreview')}</option>}
          <option value="military-1">{t('militaryUI.militaryRules')}</option><option value="interception-1">{t('interceptionUI.preview')}</option><option value="commander-capture-1">{t('captivityUI.preview')}</option><option value="city-combat-1">{t('cityAttackUI.preview')}</option><option value="diplomacy-1">{t('diplomacyUI.preview')}</option><option value="friendly-supply-1">{t('friendlySupplyUI.preview')}</option><option value="field-supply-1">{t('fieldSupplyUI.preview')}</option><option value="rail-1">{t('railUI.preview')}</option><option value="market-1">{t('marketUI.preview')}</option><option value="civic-progression-1">{t('commanderUI.civicPreview')}</option><option value="building-research-1">{t('buildingResearch.preview')}</option><option value="special-commanders-1">{t('specialCommanderUI.preview')}</option><option value="equipment-1">{t('equipmentUI.preview')}</option><option value="commanders-1">{t('commanderUI.preview')}</option><option value="research-posts-1">{t('researchUI.postPreview')}</option><option value="factions-1">{t('factionUI.preview')}</option><option value="research-3">{t('researchUI.missionPreview')}</option><option value="research-2">{t('researchUI.thermalPreview')}</option><option value="research-1">{t('researchUI.preview')}</option><option value="outposts-1">{t('outpostUI.previewRules')}</option><option value="expeditions-1">{t('bossUI.previewRules')}</option><option value="raids-1">{t('raidUI.previewRules')}</option><option value="frontier-1">{t('npcUI.previewRules')}</option><option value="exploration-1">{t('mapUI.previewRules')}</option><option value="survival-1">{t('militaryUI.survivalRules')}</option><option value="foundation-1">{t('militaryUI.foundationRules')}</option></select></label>
        <label>{t('auditReason')}<input name="reason" minLength={8} maxLength={300} required/></label>
        {mode === 'development' && <label>{t('scenarioSeed')}<input name="seed" inputMode="numeric"
          pattern="[0-9]{1,19}" maxLength={19}/></label>}
        {mode === 'development' && <label><input type="checkbox" name="manual_clock"/>
          {t('scenarioManualClock')}</label>}
        {(mode === 'development' || ruleset === 'multiplayer-1') && <label>{t(ruleset === 'multiplayer-1' ? 'season.daysDefault' : 'season.daysOptional')}
          <input type="number" name="season_days" min={90} max={180} step={1} placeholder="120"/>
        </label>}
        <p>{t('fixedSpeedExplanation')}</p><button disabled={command.busy}>{t('createWorld')}</button>
      </form></section>
      <section className="panel"><h2>{t('developmentTools')}</h2>
        {city?.world.mode !== 'development' ? <p>{t('selectDevelopmentCity')}</p> : <><p>{t('developmentTarget', { city: city.name, world: city.world.name })}</p>
          {!city.survival && <form onSubmit={event => {
            event.preventDefault(); const data = new FormData(event.currentTarget);
            command.run(`/admin/worlds/${city.world.id}/survival`, {
              reason: String(data.get('reason')).trim(), expected_revision: city.clock.revision });
          }}><h3>{t('survivalUI.activate')}</h3><p>{t('survivalUI.activationExplanation')}</p>
            <label>{t('auditReason')}<input name="reason" minLength={8} maxLength={300} required/></label>
            <button disabled={command.busy}>{t('survivalUI.activate')}</button></form>}
          <form onSubmit={event => {
            event.preventDefault(); const data = new FormData(event.currentTarget);
            const body: components['schemas']['AdvanceTime'] = { seconds: Number(data.get('seconds')),
              reason: String(data.get('reason')).trim(), expected_revision: city.clock.revision };
            command.run(`/admin/worlds/${city.world.id}/advance`, body);
          }}><h3>{t('advanceTime')}</h3><label>{t('simulationSeconds')}<input name="seconds" type="number" min={1} max={15552000} step={1} required/></label>
            <label>{t('auditReason')}<input name="reason" minLength={8} maxLength={300} required/></label><button disabled={command.busy}>{t('advanceTime')}</button>
          </form><form onSubmit={event => {
            event.preventDefault(); const data = new FormData(event.currentTarget);
            const amount = parseQuantity(String(data.get('amount')));
            if (amount === null) {
              const input = event.currentTarget.elements.namedItem('amount') as HTMLInputElement;
              input.setCustomValidity(t('errors.invalid_resource_grant')); input.reportValidity(); return;
            }
            const body: components['schemas']['GrantResources'] = { city_id: city.id,
              amounts: { [String(data.get('resource'))]: amount }, reason: String(data.get('reason')).trim(), expected_revision: city.clock.revision };
            command.run(`/admin/worlds/${city.world.id}/resources`, body);
          }}><h3>{t('generateResources')}</h3><label>{t('resource')}<select name="resource">{Object.keys(city.balances).map(resource => <option key={resource} value={resource}>{t(`resourcesNames.${resource}`)}</option>)}</select></label>
            <label>{t('resourceAmount')}<input name="amount" inputMode="decimal" pattern="[0-9]+([.,][0-9]{1,3})?" required onChange={event => event.currentTarget.setCustomValidity('')}/></label>
            <label>{t('auditReason')}<input name="reason" minLength={8} maxLength={300} required/></label><button disabled={command.busy}>{t('generateResources')}</button>
          </form>
          <p>{t('developmentIsolation')}</p></>}
          <ErrorNotice error={season.error} retry={() => void season.refetch()}/>
          {city && !season.isError && season.data?.archived && !season.data.successor_id && <form onSubmit={event => {
            event.preventDefault();
            const fields = new FormData(event.currentTarget);
            if (!window.confirm(t('season.rolloverConfirm'))) return;
            command.run(`/admin/worlds/${city.world.id}/season/rollover`, {
              name: String(fields.get('name')).trim(), reason: String(fields.get('reason')).trim(),
            } satisfies components['schemas']['RolloverSeason'], onCreated);
          }}>
            <h3>{t('season.rollover')}</h3>
            <label>{t('worldName')}<input name="name" minLength={3} maxLength={64} required/></label>
            <label>{t('auditReason')}<input name="reason" minLength={8} maxLength={300} required/></label>
            <button disabled={command.busy}>{t('season.rollover')}</button>
          </form>}
      </section></div>
    {city?.world.mode === 'development' && city.military_available && <Skirmish city={city} identity={identity} command={command} onReport={onReport}/>}
    <Moderation identity={identity} command={command}/>
    <section className="panel"><h2>{t('auditLog')}</h2><ErrorNotice error={audit.error} retry={() => void audit.refetch()}/>
      {audit.isPending && <p role="status">{t('waiting')}</p>}{audit.data?.length === 0 && <p>{t('emptyAudit')}</p>}
      <div className="audit-list">{audit.data?.map(entry => <article key={entry.id}><div className="section-heading"><strong>{t(`auditActions.${entry.action}`, { defaultValue: t('other') })}</strong>
        <time>{new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(entry.created_at))}</time></div>
        <p>{entry.reason}</p><details><summary>{t('auditDetails')}</summary><dl><dt>{t('actor')}</dt><dd>{entry.actor_id}</dd>
          <dt>{t('worldIdentifier')}</dt><dd>{entry.world_id || t('accountScope')}</dd></dl><pre>{JSON.stringify(entry.details, null, 2)}</pre></details>
      </article>)}</div>{audit.data && <Pagination offset={offset} count={audit.data.length} size={25} onChange={setOffset}/>}
    </section>
  </section>;
}
