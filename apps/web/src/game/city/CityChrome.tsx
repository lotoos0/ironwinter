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
  variant?: 'full' | 'trial';
}) {
  const {t, i18n} = useTranslation();
  const trial = variant === 'trial';
  return <>
    {trial ? <p className="trial-city-clock"><span>{t('worldTime')}</span> <time>{gameDate(gameUs, i18n.language)}</time></p>
      : <div className="section-heading city-heading"><div>
        <h1>{city.name}</h1></div><div className="city-clock"><span>{t('worldTime')}</span><time>{gameDate(gameUs, i18n.language)}</time></div></div>}
    <FactionEffects profile={city.faction_effects}/>
    {(city.world.mode === 'development' || city.alliance_available) && <ErrorNotice error={season.error} retry={() => void season.refetch()}/>}
    {season.data && !season.isError && <p className="notice">
      {t('season.status', {phase: t(`season.${season.data.phase ?? 'scheduleEnded'}`),
        end: gameDate(season.data.end_us, i18n.language)})}
    </p>}
    {season.data?.successor_id && !season.isError && <p className="notice">{t('season.successorAvailable')}</p>}
    {!trial && season.data && !season.isError && <Quests key={city.world.id} world={city.world.id}
      email={identity.email} command={command} active={season.data.phase !== null}/>}
    {!trial && (season.data?.phase || season.data?.archived) && !season.isError &&
      <Standings world={city.world.id} email={identity.email} archived={season.data.archived}/>}
    <div className="city-metrics"><span>{t('population')}: <strong>{city.population}</strong></span><span>{t('workforce')}: <strong>{city.workforce}</strong></span>
      <span>{t('constructionWorkers')}: <strong>{city.construction_workers}</strong></span><span>{t('storagePerResource')}: <strong>{format(city.capacity)}</strong></span></div>
    {city.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
  </>;
}