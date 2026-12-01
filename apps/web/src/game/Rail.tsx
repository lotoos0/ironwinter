import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type City, type Identity } from '../api/client';
import type { components } from '../api/schema';
import type { GameCommand } from './useCommand';
import { duration, ErrorNotice, gameDate, Pagination } from './common';

type Point = components['schemas']['RailPoint'];
function parsePath(text: string): Point[] | null {
  const lines = text.trim().split(/\n/);
  if (lines.length < 2 || lines.length > 65) return null;
  const points: Point[] = [];
  for (const line of lines) {
    const match = /^\s*(\d{1,3})\s*,\s*(\d{1,3})\s*$/.exec(line);
    if (!match || Number(match[1]) > 255 || Number(match[2]) > 255) return null;
    points.push({ x: Number(match[1]), y: Number(match[2]) });
  }
  return points;
}

export function Rail({ city, identity, command, stale, onCity, onMap }: {
  city: City; identity: Identity; command: GameCommand; stale: boolean; onCity: () => void; onMap: () => void;
}) {
  const { t, i18n } = useTranslation();
  const wid = city.world.id;
  const [trackPage, setTrackPage] = useState(0);
  const [historyPage, setHistoryPage] = useState(0);
  const [contactPage, setContactPage] = useState(0);
  const [permissionPage, setPermissionPage] = useState(0);
  const [direction, setDirection] = useState<'incoming' | 'outgoing'>('outgoing');
  const [mode, setMode] = useState<'build' | 'repair'>('build');
  const [text, setText] = useState('');
  const [plot, setPlot] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [recipient, setRecipient] = useState('');
  const [scope, setScope] = useState<'network' | 'endpoint'>('network');
  const [requested, setRequested] = useState<object | null>(null);
  const options = { refetchInterval: 3000, retry: false } as const;
  const overview = useQuery({ queryKey: ['game', identity.email, 'rail', wid], queryFn: () => api.rail(wid), ...options });
  const tracks = useQuery({ queryKey: ['game', identity.email, 'rail-tracks', wid, trackPage], queryFn: () => api.railTracks(wid, trackPage), ...options });
  const history = useQuery({ queryKey: ['game', identity.email, 'rail-history', wid, historyPage], queryFn: () => api.railHistory(wid, historyPage), ...options });
  const contacts = useQuery({ queryKey: ['game', identity.email, 'rail-contacts', wid, contactPage], queryFn: () => api.railContacts(wid, contactPage), ...options });
  const permissions = useQuery({ queryKey: ['game', identity.email, 'rail-permissions', wid, direction, permissionPage], queryFn: () => api.railPermissions(wid, direction, permissionPage), ...options });
  const data = overview.data;
  const stations = city.plots.filter(p => p.building === data?.rules.facility && p.level > 0);
  const station = stations.find(p => String(p.number) === plot) || stations[0];
  const points = parsePath(text);
  const body = mode === 'build' ? { plot: station?.number, points } : { plot: station?.number, track_ids: selected };
  const current = requested !== null && JSON.stringify(requested) === JSON.stringify(body);
  const unavailable = command.busy || stale || city.catching_up || overview.isError || !data || data.catching_up;
  // Cached data can remain successful while a remount fetches a newer revision.
  // Keep revision-based mutations disabled until that real read has finished.
  const blocked = unavailable || overview.isFetching;
  const quote = useQuery({ queryKey: ['game', identity.email, 'rail-quote', wid, mode, requested],
    queryFn: () => api.railQuote(wid, mode === 'repair', requested!, identity.csrf),
    // Overview polling must not repeatedly toggle/refetch the independent quote.
    enabled: current && !unavailable, retry: false, refetchInterval: 10000 });
  const cost = (values: Record<string, number>) => Object.entries(values).map(([r, n]) => `${t(`resourcesNames.${r}`)}: ${new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(n / 1000)}`).join(' · ');
  const run = (suffix: string, value: object, revision = data?.clock.revision, done?: () => void) =>
    command.run(`/worlds/${wid}/${suffix}`, { ...value, expected_revision: revision }, done);
  const known = contacts.data || [];
  const rows = tracks.data || [];
  const allPoints = rows.flatMap(r => [r.a, r.b]);
  const minX = Math.min(...allPoints.map(p => p.x), data?.home.x ?? 0) - 1;
  const minY = Math.min(...allPoints.map(p => p.y), data?.home.y ?? 0) - 1;
  const width = Math.max(3, Math.max(...allPoints.map(p => p.x), data?.home.x ?? 0) - minX + 1);
  const height = Math.max(3, Math.max(...allPoints.map(p => p.y), data?.home.y ?? 0) - minY + 1);
  const labelCity = (id: string) => id === city.id ? city.name : known.find(c => c.city_id === id)?.name || id;
  return <section className="rail-screen" aria-labelledby="rail-title">
    <p className="eyebrow">{city.name} · {city.world.name}</p><h1 id="rail-title">{t('railUI.title')}</h1>
    <p>{t('railUI.explanation')}</p><ErrorNotice error={overview.error} retry={() => void overview.refetch()}/>
    {overview.isPending && <p role="status">{t('waiting')}</p>}
    {data && <>
      {data.catching_up && <p className="notice" role="status">{t('catchingUp')}</p>}
      <section className="panel"><h2>{t('railUI.station')}</h2>
        <p>{t('railUI.home', data.home)} · {t('railUI.threshold', { value: data.rules.minimum_condition })}</p>
        <p>{t('railUI.limits', { edges: data.rules.maximum_edges, batch: data.rules.maximum_order_edges })}</p>
        <p>{t('railUI.supplies')}</p>
        {!stations.length && <p className="notice">{t('railUI.buildStation')}</p>}
        <button className="secondary" onClick={onCity}>{t('marketUI.openCity')}</button> <button className="secondary" onClick={onMap}>{t('mapUI.title')}</button>
      </section>
      <section className="panel"><h2>{t('railUI.work')}</h2>
        <fieldset disabled={blocked}><legend>{t('railUI.operation')}</legend>
          <label><input type="radio" name="rail-mode" checked={mode === 'build'} onChange={() => {setMode('build');setRequested(null);}}/>{t('railUI.build')}</label>
          <label><input type="radio" name="rail-mode" checked={mode === 'repair'} onChange={() => {setMode('repair');setRequested(null);}}/>{t('railUI.repair')}</label>
          <label>{t('railUI.station')}<select value={station?.number ?? ''} onChange={e => setPlot(e.target.value)}><option value="" disabled>{t('railUI.chooseStation')}</option>{stations.map(p => <option key={p.number} value={p.number}>{t('selectedPlot', { number: p.number + 1 })} · {t('level', { number: p.level })}</option>)}</select></label>
          {mode === 'build' ? <label>{t('railUI.path')}<textarea rows={5} maxLength={1024} value={text} placeholder={`${data.home.x},${data.home.y}\n${Math.min(255, data.home.x + 1)},${data.home.y}`} onChange={e => setText(e.target.value)}/><small>{t('railUI.pathHelp')}</small></label> : <p>{t('railUI.selectRepair')}</p>}
          <button disabled={!station || (mode === 'build' ? !points || points.length - 1 > data.rules.maximum_order_edges : !selected.length)} onClick={() => setRequested(body)}>{t('railUI.quote')}</button>
        </fieldset>
        {current && <><ErrorNotice error={quote.error} retry={() => void quote.refetch()}/>{quote.isFetching && <p role="status">{t('waiting')}</p>}
          {quote.data && !quote.isError && <div className="notice"><p>{cost(quote.data.cost)}</p><p>{t('railUI.baseWork', { time: duration(quote.data.base_work_us) })}</p><p>{t('railUI.workHelp')}</p>
            {!quote.data.affordable && <p className="shortage">{t('errors.insufficient_resources')}</p>}
            <button disabled={blocked || quote.isFetching || !quote.data.affordable} onClick={() => run(`rail/${mode}`, body, quote.data!.revision, () => {setRequested(null);setSelected([]);})}>{t('railUI.confirm')}</button></div>}</>}
      </section>
      <section className="panel"><h2>{t('railUI.network')}</h2><p>{t('railUI.networkHelp')}</p>
        <ErrorNotice error={tracks.error} retry={() => void tracks.refetch()}/>
        <svg className="rail-diagram" viewBox={`${minX} ${minY} ${width} ${height}`} role="img" aria-label={t('railUI.network')}>
          {rows.map(r => <line key={r.id} x1={r.a.x} y1={r.a.y} x2={r.b.x} y2={r.b.y} stroke={r.commissioned_us === null ? '#788494' : r.condition < data.rules.minimum_condition ? '#ed887d' : r.owned ? '#ecb65b' : '#78cad3'} strokeWidth={0.12}><title>{`${r.a.x},${r.a.y} → ${r.b.x},${r.b.y} · ${r.condition}/1000`}</title></line>)}
          <circle cx={data.home.x} cy={data.home.y} r={0.22} fill="#ffffff"/>
        </svg><p>{t('railUI.legend')}</p>
        <div className="rail-cards">{rows.map(r => <article className="rail-card" key={r.id}>
          <h3>{r.a.x},{r.a.y} → {r.b.x},{r.b.y}</h3><p>{labelCity(r.owner_city_id)} · {r.condition}/1000</p>
          <p>{t(r.commissioned_us === null ? 'railUI.reserved' : r.condition < data.rules.minimum_condition ? 'railUI.damaged' : 'railUI.usable')}</p>
          {r.owned && r.commissioned_us !== null && r.condition < 1000 && !r.job_id && <label><input type="checkbox" disabled={blocked || mode !== 'repair' || (!selected.includes(r.id) && selected.length >= data.rules.maximum_order_edges)} checked={selected.includes(r.id)} onChange={e => setSelected(e.target.checked ? [...selected, r.id] : selected.filter(id => id !== r.id))}/>{t('railUI.repair')}</label>}
        </article>)}</div>{!rows.length && !tracks.isPending && <p>{t('railUI.empty')}</p>}
        <Pagination offset={trackPage} count={rows.length} size={100} onChange={setTrackPage}/>
      </section>
      <section className="panel"><h2>{t('railUI.permissions')}</h2><p>{t('railUI.permissionHelp')}</p>
        <ErrorNotice error={contacts.error} retry={() => void contacts.refetch()}/>
        <fieldset disabled={blocked || contacts.isError}><legend>{t('railUI.grant')}</legend>
          <label>{t('railUI.recipient')}<select value={recipient} onChange={e => setRecipient(e.target.value)}><option value="">{t('railUI.chooseCity')}</option>{known.map(c => <option key={c.city_id} value={c.city_id}>{c.name} · {t(`factions.${c.faction}`)}</option>)}</select></label>
          <label>{t('railUI.scope')}<select value={scope} onChange={e => setScope(e.target.value as 'network' | 'endpoint')}><option value="network">{t('railUI.networkScope')}</option><option value="endpoint">{t('railUI.endpointScope')}</option></select></label>
          <button disabled={!known.some(c => c.city_id === recipient)} onClick={() => run('rail/permissions', { beneficiary_city_id: recipient, scope, allowed: true })}>{t('railUI.grant')}</button>
        </fieldset>
        <Pagination offset={contactPage} count={known.length} size={25} onChange={setContactPage}/>
        {!known.length && <p>{t('railUI.noContacts')}</p>}
        <label>{t('railUI.direction')}<select value={direction} onChange={e => {setDirection(e.target.value as 'incoming' | 'outgoing');setPermissionPage(0);}}><option value="outgoing">{t('railUI.outgoing')}</option><option value="incoming">{t('railUI.incoming')}</option></select></label>
        <ErrorNotice error={permissions.error} retry={() => void permissions.refetch()}/>
        {(permissions.data || []).map(p => <article className="rail-card" key={p.id}><p>{labelCity(p.owner_city_id)} → {labelCity(p.beneficiary_city_id)}</p><p>{t(p.scope === 'network' ? 'railUI.networkScope' : 'railUI.endpointScope')} · {t(p.allowed ? 'railUI.allowed' : 'railUI.revoked')}</p>
          {direction === 'outgoing' && p.allowed && <button className="secondary" disabled={blocked || permissions.isError} onClick={() => run('rail/permissions', { beneficiary_city_id: p.beneficiary_city_id, scope: p.scope, allowed: false })}>{t('railUI.revoke')}</button>}</article>)}
        <Pagination offset={permissionPage} count={permissions.data?.length || 0} size={25} onChange={setPermissionPage}/>
      </section>
      <section className="panel"><h2>{t('railUI.history')}</h2><ErrorNotice error={history.error} retry={() => void history.refetch()}/>
        {(history.data || []).map(j => <article className="rail-card" key={j.id}><h3>{t(j.kind === 'rail' ? 'railUI.build' : 'railUI.repair')} · {t(`jobStates.${j.status}`)}</h3><p>{cost(j.cost)}</p><p>{gameDate(j.started_us, i18n.language)}</p>
          {!j.provenance_available ? <p>{t('railUI.legacy')}</p> : <details><summary>{t('railUI.edges', { count: j.edges.length })}</summary><ul>{j.edges.map((e, n) => <li key={n}>{e.a?.x},{e.a?.y} → {e.b?.x},{e.b?.y} · {e.condition_before}/1000</li>)}</ul></details>}
          {j.status === 'active' && <><p>{t('railUI.cancelHelp', { percent: city.cancel_refund_percent })}</p><button className="secondary" disabled={blocked || history.isError} onClick={() => run(`jobs/${j.id}/cancel`, {})}>{t('cancelConstruction')}</button></>}
        </article>)}<Pagination offset={historyPage} count={history.data?.length || 0} size={25} onChange={setHistoryPage}/>
      </section>
    </>}
  </section>;
}
