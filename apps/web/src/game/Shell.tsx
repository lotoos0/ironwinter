import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City } from '../api/client';
import { ResourceContainer, type ResourceKey } from '../design-system';

export function useShellSeason(email:string, city?:City) {
  const world = city?.world.id;
  return useQuery({
    queryKey: ['game', email, 'season', world],
    queryFn: () => api.season(world!),
    enabled: !!city && (city.world.mode === 'development' || city.alliance_available),
    refetchInterval: query => query.state.data && !query.state.data.successor_id ? 5000 : false,
  });
}

export function Hud({city,season,stale}:{city:City;season:ReturnType<typeof useShellSeason>;stale:boolean}) {
  const {t,i18n}=useTranslation();
  const locale=i18n.language==='pl'?'pl':'en';
  const number=new Intl.NumberFormat(locale,{maximumFractionDigits:3});
  return <>
    <div className="hud" role="group" tabIndex={0} aria-label={t('resources')}>
      {Object.entries(city.balances).map(([name,value])=>{
        const flow=city.survival?.resources[name]?.net_per_hour;
        return <ResourceContainer key={name} name={name as ResourceKey} locale={locale}
          label={t('resourcesNames.'+name)} amount={value/city.quantity_scale}
          rate={flow!=null && <small className={flow<0?'negative':''}>
            {t('survivalUI.perHour',{value:number.format(flow/city.quantity_scale)})}
          </small>}/>;
      })}
    </div>
    <div className="world-line">
      <strong>{city.world.name} · ×{city.clock.speed}</strong>
      <span>{t('factions.'+city.faction)}</span>
      {city.survival && <span>{t('weatherNames.'+city.survival.weather)} · {city.survival.temperature} °C</span>}
      {season.data && !season.isError && <span>{t('shell.season')} · {t('season.'+(season.data.phase ?? 'scheduleEnded'))}</span>}
      {city.clock.paused && <strong>{t('shell.paused')}</strong>}
      {city.catching_up && <strong>{t('catchingUp')}</strong>}
      {stale && <strong role="alert">{t('shell.stale')}</strong>}
    </div>
  </>;
}
