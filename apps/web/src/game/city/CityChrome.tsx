import type {useShellSeason} from '../Shell';
import type {City, Identity} from '../../api/client';
import {FactionEffects} from '../FactionEffects';
import {ErrorNotice, gameDate} from '../common';
import {useTranslation} from 'react-i18next';
import {Quests} from '../Quests';
import {Standings} from '../Standings';
import type {GameCommand} from '../useCommand';

export function CityChrome({city, identity, command, season, gameUs, format, variant = 'full'}: {
  city: City; identity: Identity; command: GameCommand;
  season: ReturnType<typeof useShellSeason>; gameUs: number; format: (amount: number) => string;
  variant?: 'full' | 'trial-toolbar' | 'trial-fold';
}) {
  const {t, i18n} = useTranslation();
  const seasonLine = season.data && !season.isError
    ? t('season.status', {phase: t(`season.${season.data.phase ?? 'scheduleEnded'}`),
      end: gameDate(season.data.end_us, i18n.language)})
    : null;
  if (variant === 'trial-toolbar') {
    return <>
      <div className="trial-compact-chrome" role="group" aria-label={t('cityTrial.citySummary')}>
        <span className="trial-compact-time"><span>{t('worldTime')}</span> <time>{gameDate(gameUs, i18n.language)}</time></span>
        <span className="trial-compact-metrics">
          {t('population')}: <strong>{city.population}</strong>
          {' · '}{t('workforce')}: <strong>{city.workforce}</strong>
          {' · '}{t('constructionWorkers')}: <strong>{city.construction_workers}</strong>
          {' · '}{t('storagePerResource')}: <strong>{format(city.capacity)}</strong>
        </span>
      </div>
      {(city.world.mode === 'development' || city.alliance_available) &&
        <ErrorNotice error={season.error} retry={() => void season.refetch()}/>}
      {season.data?.successor_id && !season.isError &&
        <p className="notice trial-notice-inline">{t('season.successorAvailable')}</p>}
      {city.catching_up && <p className="notice trial-notice-inline" role="status">{t('catchingUp')}</p>}
    </>;
  }
  if (variant === 'trial-fold') {
    return <details className="trial-chrome-fold">
      <summary>{t('cityTrial.factionAndSeason')}</summary>
      <FactionEffects profile={city.faction_effects}/>
      {seasonLine && <p className="notice">{seasonLine}</p>}
    </details>;
  }
  return <>
    <div className="section-heading city-heading"><div>
      <h1>{city.name}</h1></div><div className="city-clock"><span>{t('worldTime')}</span><time>{gameDate(gameUs, i18n.language)}</time></div></div>
    <FactionEffects profile={city.faction_effects}/>
    {(city.world.mode === 'development' || city.alliance_available) && <ErrorNotice error={season.error} retry={() => void season.refetch()}/>}
    {seasonLine && <p className="notice">{seasonLine}</p>}
    {season.data?.successor_id && !season.isError && <p className="notice">{t('season.successorAvailable')}</p>}
    {season.data && !season.isError && <Quests key={city.world.id} world={city.world.id}
      email={identity.email} command={command} active={season.data.phase !== null}/>}
    {(season.data?.phase || season.data?.archived) && !season.isError &&
      <Standings world={city.world.id} email={identity.email} archived={season.data.archived}/>}
    <div className="city-metrics"><span>{t('population')}: <strong>{city.population}</strong></span><span>{t('workforce')}: <strong>{city.workforce}</strong></span>
      <span>{t('constructionWorkers')}: <strong>{city.construction_workers}</strong></span><span>{t('storagePerResource')}: <strong>{format(city.capacity)}</strong></span></div>
    {city.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
  </>;
}