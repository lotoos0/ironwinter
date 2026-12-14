import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type Identity } from '../api/client';
import { useCommand } from './useCommand';
import { Worlds } from './Worlds';
import { City } from './City';
import { Admin } from './Admin';
import { Chat } from './Chat';
import { Research } from './Research';
import { Commanders } from './Commanders';
import { Military } from './Military';
import { Reports } from './Reports';
import { WorldMap } from './WorldMap';
import { ErrorNotice } from './common';

const Market = lazy(() => import('./Market').then(module => ({ default: module.Market })));
const Rail = lazy(() => import('./Rail').then(module => ({ default: module.Rail })));
const Diplomacy = lazy(() => import('./Diplomacy').then(module => ({ default: module.Diplomacy })));

class MarketBoundary extends Component<{ children: ReactNode; fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

export function Game({ identity, logout, loggingOut }: { identity: Identity; logout: () => void; loggingOut: boolean }) {
  const { t } = useTranslation();
  const storageKey = `ironwinter-world:${identity.email}`;
  const [worldId, setWorldId] = useState<string | null>(() => localStorage.getItem(storageKey));
  const [page, setPage] = useState<'worlds' | 'city' | 'admin' | 'military' | 'reports' | 'map' | 'research' | 'commanders' | 'market' | 'rail' | 'diplomacy' | 'chat'>(worldId ? 'city' : 'worlds');
  const [reportId, setReportId] = useState<string | null>(null);
  const command = useCommand(identity);
  const city = useQuery({ queryKey: ['game', identity.email, 'city', worldId],
    queryFn: () => api.city(worldId!), enabled: !!worldId, refetchInterval: 3000, retry: false });
  useEffect(() => {
    const heading = document.querySelector<HTMLElement>('.game-shell h1');
    if (heading) { heading.tabIndex = -1; heading.focus(); }
  }, [page, worldId, city.data?.id]);
  function enter(id: string) { localStorage.setItem(storageKey, id); setWorldId(id); setPage('city'); }
  return <div className="game-shell">
    <nav className="command-nav" aria-label={t('navigation')}>
      <div><button className="nav-button" aria-current={page === 'worlds' ? 'page' : undefined} onClick={() => setPage('worlds')}>{t('worlds')}</button>
        {worldId && <button className="nav-button" aria-current={page === 'city' ? 'page' : undefined} onClick={() => setPage('city')}>{t('city')}</button>}
        {city.data?.research_available && <button className="nav-button" aria-current={page === 'research' ? 'page' : undefined} onClick={() => setPage('research')}>{t('researchUI.title')}</button>}
        {city.data?.commanders_available && <button className="nav-button" aria-current={page === 'commanders' ? 'page' : undefined} onClick={() => setPage('commanders')}>{t('commanderUI.title')}</button>}
        {city.data?.market_available && <button className="nav-button" aria-current={page === 'market' ? 'page' : undefined} onClick={() => setPage('market')}>{t('marketUI.title')}</button>}
        {city.data?.rail_available && <button className="nav-button" aria-current={page === 'rail' ? 'page' : undefined} onClick={() => setPage('rail')}>{t('railUI.title')}</button>}
        {city.data?.diplomacy_available && <button className="nav-button" aria-current={page === 'diplomacy' ? 'page' : undefined} onClick={() => setPage('diplomacy')}>{t('diplomacyUI.title')}</button>}
        {city.data?.alliance_available && <button className="nav-button" aria-current={page === 'chat' ? 'page' : undefined} onClick={() => setPage('chat')}>{t('chat.title')}</button>}
        {city.data?.exploration_available && <button className="nav-button" aria-current={page === 'map' ? 'page' : undefined} onClick={() => setPage('map')}>{t('mapUI.title')}</button>}
        {city.data?.military_available && <button className="nav-button" aria-current={page === 'military' ? 'page' : undefined} onClick={() => setPage('military')}>{t('militaryUI.title')}</button>}
        {city.data?.military_available && <button className="nav-button" aria-current={page === 'reports' ? 'page' : undefined} onClick={() => setPage('reports')}>{t('battleUI.title')}</button>}
        {identity.role === 'admin' && <button className="nav-button" aria-current={page === 'admin' ? 'page' : undefined} onClick={() => setPage('admin')}>{t('gameMaster')}</button>}</div>
      <div className="identity"><span>{identity.email}</span><button className="secondary" disabled={loggingOut || command.pending} onClick={logout}>{t('logout')}</button></div>
    </nav>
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
    {page === 'city' && city.data && <City key={city.data.id} city={city.data} identity={identity} command={command} stale={city.isError}/>}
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
  </div>;
}
