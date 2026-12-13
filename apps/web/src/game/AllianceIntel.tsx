import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { City } from '../api/client';
import type { components } from '../api/schema';
import { gameDate } from './common';
import type { GameCommand } from './useCommand';

type Roster = components['schemas']['RosterView'];
type Address = components['schemas']['ObservationAddress'];

export function AllianceIntel({ roster, city, command, disabled }: {
  roster: Roster; city: City; command: GameCommand; disabled: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [selected, setSelected] = useState('');
  const peers = roster.members.filter(m => m.city_id !== city.id);
  const recipient = peers.find(m => m.city_id === selected);
  const prior = roster.reports.find(r => r.sender_id === city.id && r.recipient_id === selected);
  const path = `/worlds/${city.world.id}/alliances/intel`;
  const address = (id: string, revision: number): Address => ({
    alliance_id: roster.alliance_id, expected_alliance_revision: roster.revision,
    recipient_id: id, expected_report_revision: revision,
  });
  return <section aria-label={t('intelUI.title')}>
    <h3>{t('intelUI.title')}</h3>
    <p>{t('intelUI.help')}</p>
    {peers.length ? <form onSubmit={event => {
      event.preventDefault();
      if (!recipient || disabled) return;
      const data = new FormData(event.currentTarget);
      const x = Number(data.get('x')), y = Number(data.get('y'));
      const action = prior ? t('intelUI.replace') : t('intelUI.share');
      if (window.confirm(t('intelUI.confirm', { action, name: recipient.city_name, x, y })))
        command.run(path + '/share', { ...address(selected, prior?.revision ?? 0), x, y } satisfies
          components['schemas']['ShareObservation']);
    }}>
      <label>{t('intelUI.recipient')}<select value={recipient?.city_id ?? ''} disabled={command.busy}
        required onChange={event => setSelected(event.target.value)}>
        <option value="">{t('diplomacyUI.chooseCity')}</option>
        {peers.map(m => <option key={m.city_id} value={m.city_id}>{m.city_name}</option>)}
      </select></label>
      <div className="action-buttons">
        {['x', 'y'].map(axis => <label key={axis}>{axis.toUpperCase()}
          <input type="number" inputMode="numeric" name={axis} min={0} max={255} required disabled={command.busy}/>
        </label>)}
      </div>
      <button disabled={disabled || !recipient}>{prior ? t('intelUI.replace') : t('intelUI.share')}</button>
    </form> : <p>{t('intelUI.noPeers')}</p>}
    {roster.reports.map(report => {
      const sent = report.sender_id === city.id;
      const peer = peers.find(m => m.city_id === (sent ? report.recipient_id : report.sender_id));
      if (!peer) return null;
      return <article className="rail-card" key={report.revision}>
        <div>
          <strong>{t(sent ? 'intelUI.to' : 'intelUI.from', { name: peer.city_name })} · ({report.x}, {report.y})</strong>
          <p>{t('intelUI.observed', { time: gameDate(report.observed_us, i18n.language) })}</p>
          <p>{t('intelUI.shared', { time: gameDate(report.shared_us, i18n.language) })}</p>
          <p>{t(`terrainNames.${report.terrain}`)} · {t('mapUI.resource')} {report.resource
            ? t(`resourcesNames.${report.resource}`) : t('mapUI.none')}</p>
          {report.city_name && <p>{t('city')} · {report.city_name}</p>}
          {report.camp_kind && <p>{t(`npcKinds.${report.camp_kind}`)}</p>}
          {report.outpost_name && <p>{t('intelUI.post')} · {report.outpost_name}</p>}
        </div>
        {sent && <button className="secondary" disabled={disabled} onClick={() => {
          if (window.confirm(t('intelUI.confirm', { action: t('intelUI.revoke'), name: peer.city_name,
            x: report.x, y: report.y }))) command.run(path + '/revoke', address(peer.city_id, report.revision));
        }}>{t('intelUI.revoke')}</button>}
      </article>;
    })}
  </section>;
}
