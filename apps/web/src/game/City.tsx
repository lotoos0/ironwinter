import type { useShellSeason } from './Shell';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { City as CityState, Identity } from '../api/client';
import type { GameCommand } from './useCommand';
import { Survival } from './Survival';
import { CityChrome } from './city/CityChrome';
import { PlotDetails } from './city/PlotDetails';
import { ConstructionQueue } from './city/ConstructionQueue';
import { ResourceLedger } from './city/ResourceLedger';
import { useGameClock } from './city/useGameClock';
import { makeAmountFormatter } from './city/formatAmount';
import { activeConstructionJobs, constructionBlocked } from './city/construction';

export function City({ city, identity, command, stale, season }: {
  season: ReturnType<typeof useShellSeason>; city: CityState; identity: Identity; command: GameCommand; stale: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [plotNumber, setPlot] = useState(0);
  const [choice, setChoice] = useState('');
  const gameUs = useGameClock(city.clock);
  const format = makeAmountFormatter(city, i18n.language);
  const active = activeConstructionJobs(city);
  const blocked = constructionBlocked(command.busy, stale, city.catching_up);
  return <>
    <CityChrome city={city} identity={identity} command={command} season={season} gameUs={gameUs} format={format}/>
    <Survival key={city.id} city={city} command={command} blocked={blocked}/>
    <div className="city-layout"><section className="city-map panel" aria-labelledby="plots-heading">
      <div className="section-heading"><h2 id="plots-heading">{t('cityPlots')}</h2><span className="eyebrow">{t('heatRings')}</span></div>
      <div className="plot-grid">{city.plots.map(p => {
        const job = active.find(j => j.plot === p.number);
        return <button key={p.number} className={`plot ${p.number === 0 ? 'generator-plot' : ''} ${!p.unlocked ? 'locked' : ''}`}
          aria-pressed={p.number === plotNumber} aria-label={t('plotLabel', { number: p.number + 1, building: t(p.building ? `buildings.${p.building}` : 'emptyPlot') })}
          onClick={() => { setPlot(p.number); setChoice(''); }}>
          <span className="plot-number">{String(p.number + 1).padStart(2, '0')} / {t('ring', { number: p.ring })}</span>
          <span className={`building-mark mark-${p.building || 'empty'}`} aria-hidden="true"/>
          <strong>{t(p.building ? `buildings.${p.building}` : 'emptyPlot')}</strong>
          <span>{!p.unlocked ? t('lockedPlot') : job ? t('buildingInProgress') : t('level', { number: p.level })}</span>
        </button>;
      })}</div>
    </section><aside className="panel plot-details" aria-labelledby="plot-heading">
      <PlotDetails city={city} plotNumber={plotNumber} choice={choice} onChoice={setChoice} command={command}
        blocked={blocked} gameUs={gameUs} format={format}/>
    </aside></div>
    <ConstructionQueue city={city} command={command} blocked={blocked} gameUs={gameUs}/>
    <ResourceLedger city={city} identity={identity} format={format}/>
  </>;
}