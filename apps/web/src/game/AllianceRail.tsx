import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { City } from '../api/client';
import type { components } from '../api/schema';
import type { GameCommand } from './useCommand';

export function AllianceRail({ city, roster, command, disabled }: {
  city: City; roster: components['schemas']['RosterView']; command: GameCommand; disabled: boolean;
}) {
  const { t } = useTranslation();
  const [selected, setSelected] = useState('');
  const peers = roster.members.filter(m => m.city_id !== city.id);
  const peer = peers.find(m => m.city_id === selected);
  const rail = roster.rail;
  if (!rail || !peers.length) return null;
  return <section className="rail-card" aria-label={t('allianceRail.title')}>
    <h3>{t('allianceRail.title')}</h3>
    <p>{t('allianceRail.rules')}</p>
    <label>{t('allianceRail.partner')}<select value={peer?.city_id ?? ''}
      onChange={event => setSelected(event.target.value)} disabled={command.busy}>
      <option value="">{t('allianceRail.choose')}</option>
      {peers.map(m => <option key={m.city_id} value={m.city_id}>{m.city_name}</option>)}
    </select></label>
    {peer && (['network', 'endpoint'] as const).map(scope => {
      const label = t(scope === 'network' ? 'railUI.networkScope' : 'railUI.endpointScope');
      const sent = rail.find(p => p.scope === scope && p.owner === city.id && p.beneficiary === selected);
      const received = rail.find(p => p.scope === scope && p.owner === selected && p.beneficiary === city.id);
      const status = (grant: typeof sent) => !grant ? t('allianceRail.none')
        : grant.bound ? t('allianceRail.bound') : t('allianceRail.direct');
      const action = t(sent ? 'railUI.revoke' : 'railUI.grant');
      return <article key={scope}>
        <h4>{label}</h4>
        <p>{t('railUI.incoming')} · {status(received)}</p>
        <p>{t('railUI.outgoing')} · {status(sent)}</p>
        {sent && !sent.bound ? <p>{t('allianceRail.manage')}</p> :
          <button disabled={disabled} onClick={() => {
            if (disabled || !window.confirm(t('allianceRail.confirm', { action, scope: label, name: peer.city_name }))) return;
            command.run(`/worlds/${city.world.id}/alliances/rail`, {
              alliance_id: roster.alliance_id, expected_alliance_revision: roster.revision,
              beneficiary_city_id: selected, scope, allowed: !sent, expected_permission_id: sent?.permit_id ?? null,
            } satisfies components['schemas']['ShareRail']);
          }}>{action} · {label}</button>}
      </article>;
    })}
  </section>;
}
