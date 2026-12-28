import {useTranslation} from 'react-i18next';

export default function TrialDiagnostics(props: {
  study: boolean; setStudy: (value: boolean) => void;
  prefix: string; setLegacy: (legacy: boolean) => void; setFallback: (value: boolean) => void; setFailed: (value: boolean) => void;
  view: string; setView: (value: string) => void;
  arrangement: string; setArrangement: (value: string) => void;
  variable: string[]; title: (id: string | null | undefined) => string;
  rings: boolean; setRings: (value: boolean) => void;
  roads: boolean; setRoads: (value: boolean) => void;
  illustrated: boolean; base: string | undefined; failed: boolean; setFallbackFlag: (value: boolean) => void;
  buildings: boolean; ground: number; setGround: (value: number | ((n: number) => number)) => void;
}) {
  const {t} = useTranslation();
  const {
    study, setStudy, prefix, setLegacy, setFallback, setFailed, view, setView, arrangement, setArrangement,
    variable, title, rings, setRings, roads, setRoads, illustrated, base, failed, setFallbackFlag,
    buildings, ground, setGround,
  } = props;
  return <details className="trial-diagnostics">
    <summary>{t('cityTrial.diagnostics')}</summary>
    <div className="terrain-controls" role="radiogroup" aria-label={t('cityTrial.dataSource')}>
      <button role="radio" aria-checked={study ? 'true' : 'false'} type="button" onClick={() => setStudy(true)}>{t('cityTrial.artStudy')}</button>
      <button role="radio" aria-checked={study ? 'false' : 'true'} type="button" onClick={() => setStudy(false)}>{t('cityTrial.livePlots')}</button>
      <select aria-label={t('cityTrial.terrain')} name="plate" value={prefix}
        onChange={event => {setLegacy(event.target.value === 'terrain'); setFallback(false); setFailed(false);}}>
        <option value="terrain-v2">{t('cityTrial.terrain')} v2</option>
        <option value="terrain">{t('cityTrial.terrain')} v1</option>
      </select>
      <select aria-label={t('cityTrial.view')} value={view} onChange={event => setView(event.target.value)}>
        <option value="interactive">{t('cityTrial.inspectPlots')}</option>
        <option value="clean">{t('cityTrial.terrainOnly')}</option>
        <option value="registration">{t('cityTrial.registration')}</option>
        <option value="buildings">{t('cityTrial.buildingsOnly')}</option>
      </select>
      {study && <select name="study" aria-label={t('cityTrial.artStudy')} value={arrangement}
        onChange={event => setArrangement(event.target.value)}>
        <option value="full">{t('cityTrial.originalTwelve')}</option>
        <option value="original">{t('cityTrial.nineAndLocks')}</option>
        <option value="batch1">{t('cityTrial.newBatchOne')}</option>
        <option value="batch2">{t('cityTrial.newBatchTwo')}</option>
        {variable.map(id => <option key={id} value={id}>{title(id)} × 10</option>)}
      </select>}
      <label><input type="checkbox" name="rings" checked={rings && view !== 'clean'} disabled={view === 'clean'}
        onChange={e => setRings(e.target.checked)}/>{t('heatRings')}</label>
      <label><input type="checkbox" name="roads" checked={roads && view !== 'clean'} disabled={view === 'clean'}
        onChange={e => setRoads(e.target.checked)}/>{t('cityTrial.roadGuides')}</label>
      <label><input type="checkbox" name="fallback" checked={!illustrated} disabled={!base || failed}
        onChange={e => setFallbackFlag(e.target.checked)}/>{t('cityTrial.procedural')}</label>
    </div>
    <div className="terrain-controls surface-options">
      <button type="button" name="baseline" disabled={!buildings} aria-pressed={ground === 8} onClick={() => setGround(8)}>UI-03D · {t('cityTrial.before')}</button>
      <button type="button" name="combined" disabled={!buildings} aria-pressed={ground === 7} onClick={() => setGround(7)}>{t('cityTrial.allLayers')}</button>
      {(['network', 'blend', 'contact'] as const).map((name, i) =>
        <label key={name}><input type="checkbox" name={name} disabled={!buildings} checked={buildings && !!(ground & (1 << i))}
          onChange={() => setGround(value => (value & 7) ^ (1 << i))}/>
          {[t('cityTrial.snowRoads'), t('cityTrial.foundationSnow'), t('cityTrial.contactShadows')][i]}
        </label>)}
    </div>
  </details>;
}