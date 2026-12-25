import {Component, lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {useTranslation} from 'react-i18next';
import type {City as CityState, Identity} from '../api/client';
import type {useShellSeason} from './Shell';
import type {GameCommand} from './useCommand';
import type {TrialExtraPanel} from '../city-trial/Trial';
import {City} from './City';
import {readCityViewPreference, writeCityViewPreference} from './cityViewPreference';

class ModernCityBoundary extends Component<
  {
    children: ReactNode;
    notice: ReactNode;
    onError: () => void;
    renderClassic: (retryModern: () => void) => ReactNode;
    command: GameCommand;
  },
  {failed: boolean}
> {
  state = {failed: false};
  static getDerivedStateFromError() { return {failed: true}; }
  componentDidCatch() { this.props.onError(); }
  render() {
    if (this.state.failed) {
      const retry = () => {
        if (this.props.command.pending || this.props.command.uncertain) return;
        window.location.reload();
      };
      return this.props.renderClassic(retry);
    }
    return this.props.children;
  }
}

export function CityView({city, identity, command, stale, season, panel, onPanelChange, onModernShell,
  shellFocusToken, shellFocusHeadingId, onShellFocusConsumed}: {
  city: CityState; identity: Identity; command: GameCommand; stale: boolean;
  season: ReturnType<typeof useShellSeason>; panel: TrialExtraPanel;
  onPanelChange: (panel: TrialExtraPanel) => void;
  onModernShell: (modern: boolean) => void;
  shellFocusToken: number; shellFocusHeadingId: string; onShellFocusConsumed: () => void;
}) {
  const {t} = useTranslation();
  const [preferModern, setPreferModern] = useState(() => readCityViewPreference(identity.email) === 'modern');
  const [autoFallback, setAutoFallback] = useState(false);
  const [modernLoadKey, setModernLoadKey] = useState(0);
  const useClassic = !preferModern || autoFallback;

  const ModernCity = useMemo(
    () => lazy(() => import('../city-trial/Trial')),
    [modernLoadKey],
  );

  const reportedModern = useRef<boolean | null>(null);
  useEffect(() => {
    const modern = !useClassic;
    if (reportedModern.current === modern) return;
    reportedModern.current = modern;
    onModernShell(modern);
  }, [useClassic, onModernShell]);

  const cityProps = {city, identity, command, stale, season};
  const switchClassic = () => {
    setPreferModern(false);
    setAutoFallback(false);
    writeCityViewPreference(identity.email, 'classic');
    onPanelChange('none');
    onShellFocusConsumed();
  };
  const switchModern = () => {
    if (command.pending || command.uncertain) return;
    setPreferModern(true);
    setAutoFallback(false);
    writeCityViewPreference(identity.email, 'modern');
    setModernLoadKey(key => key + 1);
  };
  const retryModernLoad = () => {
    if (command.pending || command.uncertain) return;
    setAutoFallback(false);
    setPreferModern(true);
    setModernLoadKey(key => key + 1);
  };

  const classicBlock = (showModernButton: boolean, onRetry?: () => void) => <>
    {autoFallback && <>
      <p className="notice" role="status">{t('cityView.fallbackNotice')}</p>
      {showModernButton && <button type="button" className="secondary city-view-toggle" onClick={onRetry ?? switchModern}
        disabled={command.pending || command.uncertain}>
        {t('cityView.switchModern')}
      </button>}
    </>}
    {!autoFallback && showModernButton && <button type="button" className="secondary city-view-toggle" onClick={onRetry ?? switchModern}
      disabled={command.pending || command.uncertain}>
      {t('cityView.switchModern')}
    </button>}
    <City {...cityProps}/>
  </>;

  if (useClassic) {
    return classicBlock(true, autoFallback ? retryModernLoad : switchModern);
  }

  return <ModernCityBoundary key={modernLoadKey}
    notice={<p className="notice" role="status">{t('cityView.fallbackNotice')}</p>}
    command={command}
    onError={() => setAutoFallback(true)}
    renderClassic={retry => classicBlock(true, retry)}>
    <Suspense fallback={<p role="status">{t('waiting')}</p>}>
      <ModernCity {...cityProps} playerView panel={panel} onPanelChange={onPanelChange} onSwitchClassic={switchClassic}
        shellFocusToken={shellFocusToken} shellFocusHeadingId={shellFocusHeadingId} onShellFocusConsumed={onShellFocusConsumed}/>
    </Suspense>
  </ModernCityBoundary>;
}