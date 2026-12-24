import {Component, lazy, Suspense, useEffect, useState, type ReactNode} from 'react';
import {useTranslation} from 'react-i18next';
import type {City as CityState, Identity} from '../api/client';
import type {useShellSeason} from './Shell';
import type {GameCommand} from './useCommand';
import type {TrialExtraPanel} from '../city-trial/Trial';
import {City} from './City';
import {readCityViewPreference, writeCityViewPreference} from './cityViewPreference';

const ModernCity = lazy(() => import('../city-trial/Trial'));

class ModernCityBoundary extends Component<
  {children: ReactNode; notice: ReactNode; onError: () => void; renderClassic: () => ReactNode},
  {failed: boolean}
> {
  state = {failed: false};
  static getDerivedStateFromError() { return {failed: true}; }
  componentDidCatch() { this.props.onError(); }
  render() {
    if (this.state.failed) {
      return <>
        {this.props.notice}
        {this.props.renderClassic()}
      </>;
    }
    return this.props.children;
  }
}

export function CityView({city, identity, command, stale, season, panel, onPanelChange, onModernShell}: {
  city: CityState; identity: Identity; command: GameCommand; stale: boolean;
  season: ReturnType<typeof useShellSeason>; panel: TrialExtraPanel;
  onPanelChange: (panel: TrialExtraPanel) => void;
  onModernShell: (modern: boolean) => void;
}) {
  const {t} = useTranslation();
  const [preferModern, setPreferModern] = useState(() => readCityViewPreference(identity.email) === 'modern');
  const [autoFallback, setAutoFallback] = useState(false);
  const [boundaryKey, setBoundaryKey] = useState(0);
  const useClassic = !preferModern || autoFallback;

  useEffect(() => { onModernShell(!useClassic); }, [useClassic, onModernShell]);

  const cityProps = {city, identity, command, stale, season};
  const switchClassic = () => {
    setPreferModern(false);
    setAutoFallback(false);
    writeCityViewPreference(identity.email, 'classic');
  };
  const switchModern = () => {
    setPreferModern(true);
    setAutoFallback(false);
    writeCityViewPreference(identity.email, 'modern');
    setBoundaryKey(key => key + 1);
  };

  const classicBlock = (showModernButton: boolean) => <>
    <City {...cityProps}/>
    {showModernButton && <button type="button" className="secondary city-view-toggle" onClick={switchModern}>
      {t('cityView.switchModern')}
    </button>}
  </>;

  if (useClassic) {
    return <>
      {autoFallback && <p className="notice" role="status">{t('cityView.fallbackNotice')}</p>}
      {classicBlock(true)}
    </>;
  }

  return <ModernCityBoundary key={boundaryKey}
    notice={<p className="notice" role="status">{t('cityView.fallbackNotice')}</p>}
    onError={() => setAutoFallback(true)}
    renderClassic={() => classicBlock(true)}>
    <Suspense fallback={<p role="status">{t('waiting')}</p>}>
      <ModernCity {...cityProps} playerView panel={panel} onPanelChange={onPanelChange} onSwitchClassic={switchClassic}/>
    </Suspense>
  </ModernCityBoundary>;
}