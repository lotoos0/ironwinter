import { Component, lazy, Suspense, useCallback, useEffect, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type Identity } from '../api/client';
import { useCommand } from './useCommand';
import { Worlds } from './Worlds';
import { CityView } from './CityView';
import { readCityViewPreference } from './cityViewPreference';
import { City } from './City';
import { Admin } from './Admin';
import { Chat } from './Chat';
import { Research } from './Research';
import { Commanders } from './Commanders';
import { Military } from './Military';
import { Reports } from './Reports';
import { WorldMap } from './WorldMap';
import { Branding, NavigationButton } from '../design-system';
import { Hud, useShellSeason } from './Shell';
import { ErrorNotice } from './common';

const Market = lazy(() => import('./Market').then(module => ({ default: module.Market })));
const CityTrial = lazy(() => import('../city-trial/Trial'));
const cityTrialBuild = import.meta.env.MODE === 'city-trial';
const Rail = lazy(() => import('./Rail').then(module => ({ default: module.Rail })));
const Diplomacy = lazy(() => import('./Diplomacy').then(module => ({ default: module.Diplomacy })));

class MarketBoundary extends Component<{ children: ReactNode; fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

export function Game({ identity, logout, loggingOut, picker }: { picker:ReactNode; identity: Identity; logout: () => void; loggingOut: boolean }) {
  const { t, i18n } = useTranslation();
  const storageKey = `ironwinter-world:${identity.email}`;
  const [worldId, setWorldId] = useState<string | null>(() => localStorage.getItem(storageKey));
  const [page, setPage] = useState<'worlds' | 'city' | 'admin' | 'military' | 'reports' | 'map' | 'research' | 'commanders' | 'market' | 'rail' | 'diplomacy' | 'chat'>(worldId ? 'city' : 'worlds');
  const [reportId, setReportId] = useState<string | null>(null);
  const command = useCommand(identity);
  const city = useQuery({ queryKey: ['game', identity.email, 'city', worldId],
    queryFn: () => api.city(worldId!), enabled: !!worldId, refetchInterval: 3000, retry: false });
  const season = useShellSeason(identity.email,city.data);
  const [expanded,expand]=useState(false);
  const [modernCityShell, setModernCityShell] = useState(false);
  useEffect(() => {
    window.scrollTo(0,0);
    if (page === 'city' && modernCityShell) return;
    const heading = document.querySelector<HTMLElement>('.game-shell h1');
    if (heading) { heading.tabIndex = -1; heading.focus({preventScroll:true}); }
  }, [page, worldId, city.data?.id, modernCityShell]);
  const [trialPanel, setTrialPanel] = useState<'none' | 'survival' | 'quests' | 'standings' | 'ledger'>('none');
  const [trialClassic, setTrialClassic] = useState(false);
  const [shellFocus, setShellFocus] = useState({headingId: '', token: 0});
  const requestShellFocus = useCallback((headingId: string) => {
    setShellFocus(s => ({headingId, token: s.token + 1}));
  }, []);
  const clearShellFocus = useCallback(() => {
    setShellFocus(s => (s.headingId ? {headingId: '', token: 0} : s));
  }, []);
  function enter(id: string) { localStorage.setItem(storageKey, id); setReportId(null); setWorldId(id); navigate('city'); }
  const inModernCity = page === 'city' && Boolean(city.data) && modernCityShell;
  useEffect(() => {
    if (page !== 'city' || !shellFocus.headingId || modernCityShell) return;
    let attempts = 0;
    const id = shellFocus.headingId;
    const tick = () => {
      const el = document.getElementById(id);
      if (el) {
        el.focus({preventScroll: false});
        clearShellFocus();
        return;
      }
      if (++attempts < 120) requestAnimationFrame(tick);
    };
    tick();
  }, [page, shellFocus.token, shellFocus.headingId, modernCityShell, city.data?.id]);
  const handleModernShell = useCallback((modern: boolean) => {
    setModernCityShell(modern);
  }, []);
  function navigate(next: typeof page, anchor?: string) {
    expand(false);
    if (next === 'city' && (anchor === 'survival-heading' || anchor === 'quest-heading')) {
      const panelId = anchor === 'survival-heading' ? 'survival' : 'quests';
      const useModern = page === 'city' ? modernCityShell : readCityViewPreference(identity.email) === 'modern';
      if (useModern) setTrialPanel(panelId);
      else setTrialPanel('none');
      requestShellFocus(anchor);
      setPage('city');
      return;
    }
    if (next !== 'city') setTrialPanel('none');
    clearShellFocus();
    setPage(next);
    if (anchor) requestAnimationFrame(() => document.getElementById(anchor)?.focus());
    else if (next === page) window.scrollTo(0, 0);
  }
  return <div className={'game-shell' + (inModernCity ? ' game-shell-city-trial' : '')}>
    <header className="mast">
      <Branding/>
      <div className="identity"><span>{identity.email}</span>{picker}
        <button className="secondary" disabled={loggingOut || command.pending} onClick={logout}>{t('logout')}</button>
      </div>
    </header>
    {city.data && page!=='worlds' && <Hud city={city.data} season={season} stale={city.isError}/>}
    <button id="rail-trigger" className="rail-toggle secondary" aria-expanded={expanded} aria-controls="destinations" onClick={()=>expand(!expanded)}>{t('navigation')}</button>
    <div className="playfield" onKeyDown={event=>{
      if(expanded && event.key==='Escape'){
        expand(false);
        document.getElementById('rail-trigger')?.focus();
      }
    }}>
    <nav id="destinations" aria-label={t('navigation')}><div><NavigationButton active={page === 'worlds'} onClick={()=>navigate('worlds')}>{t('worlds')}</NavigationButton>
        {worldId && <NavigationButton icon="city" active={page === 'city'} onClick={()=>navigate('city')}>{t('city')}</NavigationButton>}
        {city.data?.research_available && <NavigationButton icon="research" active={page === 'research'} onClick={()=>navigate('research')}>{t('researchUI.title')}</NavigationButton>}
        {city.data?.commanders_available && <NavigationButton icon="commanders" active={page === 'commanders'} onClick={()=>navigate('commanders')}>{t('commanderUI.title')}</NavigationButton>}
        {city.data?.market_available && <NavigationButton icon="trade" active={page === 'market'} onClick={()=>navigate('market')}>{t('marketUI.title')}</NavigationButton>}
        {city.data?.rail_available && <NavigationButton active={page === 'rail'} onClick={()=>navigate('rail')}>{t('railUI.title')}</NavigationButton>}
        {city.data?.diplomacy_available && <NavigationButton icon="alliance" active={page === 'diplomacy'} onClick={()=>navigate('diplomacy')}>{t('diplomacyUI.title')}</NavigationButton>}
        {city.data?.alliance_available && <NavigationButton active={page === 'chat'} onClick={()=>navigate('chat')}>{t('chat.title')}</NavigationButton>}
        {city.data?.exploration_available && <NavigationButton icon="world" active={page === 'map'} onClick={()=>navigate('map')}>{t('mapUI.title')}</NavigationButton>}
        {city.data?.military_available && <NavigationButton icon="armies" active={page === 'military'} onClick={()=>navigate('military')}>{t('militaryUI.title')}</NavigationButton>}
        {city.data?.military_available && <NavigationButton icon="reports" active={page === 'reports'} onClick={()=>navigate('reports')}>{t('battleUI.title')}</NavigationButton>}
        {city.data?.survival && <NavigationButton icon="production" active={false} onClick={()=>navigate('city','survival-heading')}>{t('shell.production')}</NavigationButton>}
        {season.data && !season.isError && <NavigationButton icon="quests" active={false} onClick={()=>navigate('city','quest-heading')}>{t('quests.title')}</NavigationButton>}
        {identity.role === 'admin' && <NavigationButton active={page === 'admin'} onClick={()=>navigate('admin')}>{t('gameMaster')}</NavigationButton>}</div></nav>
    <div className="workspace">
    <div className="command-feedback" role="status" aria-live="polite">
      {command.pending ? t('commandPending') : command.uncertain ? <div className="notice"><p>{t('commandUncertain')}</p>
        {command.error === 'rate_limited' && <p>{t('errors.rate_limited')}</p>}
        <button onClick={command.retry}>{t('retryCommand')}</button></div>
        : command.error ? <p className="shortage">{t(`errors.${command.error}`, { defaultValue: t('failed') })}</p>
          : command.succeeded ? <span>{t('commandConfirmed')}</span> : null}
    </div>
    {page === 'chat' && city.data?.alliance_available && !city.isError && <Chat city={city.data} key={city.data.id} identity={identity} command={command}/>}
    {page === 'worlds' && <Worlds identity={identity} command={command} enter={enter}/>}
    {page !== 'worlds' && worldId && <ErrorNotice error={city.error} retry={() => void city.refetch()}/>}
    {page === 'city' && city.isPending && <p role="status">{t('waiting')}</p>}
    {page === 'city' && city.data && (cityTrialBuild ? (trialClassic ?
      <City key={city.data.id} city={city.data} identity={identity} command={command} stale={city.isError} season={season}/> :
      <Suspense fallback={<p role="status">{t('waiting')}</p>}>
        <CityTrial key={city.data.id} city={city.data} close={() => setTrialClassic(true)} identity={identity}
          command={command} season={season} stale={city.isError} panel={trialPanel} onPanelChange={setTrialPanel}
          onSwitchClassic={() => setTrialClassic(true)}/>
      </Suspense>) :
      <CityView key={city.data.id} city={city.data} identity={identity} command={command} stale={city.isError}
        season={season} panel={trialPanel} onPanelChange={setTrialPanel} onModernShell={handleModernShell}
        shellFocusToken={shellFocus.token} shellFocusHeadingId={shellFocus.headingId} onShellFocusConsumed={clearShellFocus}/>)}
    {page === 'map' && city.data?.exploration_available && <WorldMap key={city.data.id} city={city.data} identity={identity} command={command} stale={city.isError} refreshing={city.isFetching} onReport={id => {setReportId(id);setPage('reports');}}/>}
    {page === 'research' && city.data?.research_available && <Research key={city.data.id} city={city.data} identity={identity} command={command} stale={city.isError}/>}
    {page === 'commanders' && city.data?.commanders_available && <Commanders key={city.data.id} city={city.data} identity={identity} command={command} stale={city.isError} refreshing={city.isFetching}/>}
    {page === 'market' && city.data?.market_available && <MarketBoundary key={city.data.id} fallback={<div className="notice error" role="alert"><p>{t('marketUI.loadError')}</p><button disabled={command.pending} onClick={() => window.location.reload()}>{t('marketUI.reloadGame')}</button></div>}>
      <Suspense fallback={<p role="status">{t('waiting')}</p>}><Market city={city.data} identity={identity} command={command} stale={city.isError} onCity={() => setPage('city')} onMilitary={() => setPage('military')}/></Suspense>
    </MarketBoundary>}
    {page === 'rail' && city.data?.rail_available && <MarketBoundary key={'rail-' + city.data.id} fallback={<div className="notice error" role="alert"><p>{t('railUI.loadError')}</p><button disabled={command.pending} onClick={() => window.location.reload()}>{t('marketUI.reloadGame')}</button></div>}>
      <Suspense fallback={<p role="status">{t('waiting')}</p>}><Rail city={city.data} identity={identity} command={command} stale={city.isError} onCity={() => setPage('city')} onMap={() => setPage('map')}/></Suspense>
    </MarketBoundary>}
    {page === 'diplomacy' && city.data?.diplomacy_available && <MarketBoundary key={'diplomacy-' + city.data.id} fallback={<div className="notice error" role="alert"><p>{t('diplomacyUI.loadError')}</p><button disabled={command.pending} onClick={() => window.location.reload()}>{t('marketUI.reloadGame')}</button></div>}>
      <Suspense fallback={<p role="status">{t('waiting')}</p>}><Diplomacy city={city.data} identity={identity} command={command} stale={city.isError} refreshing={city.isFetching} onReport={id => { setReportId(id); setPage('reports'); }}/></Suspense>
    </MarketBoundary>}
    {page === 'military' && city.data?.military_available && <Military key={city.data.id} city={city.data} identity={identity} command={command} stale={city.isError}/>}
    {page === 'reports' && city.data?.military_available && worldId && <Reports key={worldId} worldId={worldId} identity={identity} initialId={reportId}/>}
    {page === 'admin' && identity.role === 'admin' && <Admin identity={identity} command={command} city={city.data} onCreated={() => setPage('worlds')} onReport={id => { setReportId(id); setPage('reports'); }}/>}
    </div></div>
  </div>;
}
