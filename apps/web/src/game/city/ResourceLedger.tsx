import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {useTranslation} from 'react-i18next';
import {api, type City, type Identity} from '../../api/client';
import {gameDate, Pagination, ErrorNotice} from '../common';

export function ResourceLedger({city, identity, format}: {
  city: City; identity: Identity; format: (amount: number) => string;
}) {
  const {t, i18n} = useTranslation();
  const [showLedger, setShowLedger] = useState(false);
  const [offset, setOffset] = useState(0);
  const ledger = useQuery({queryKey: ['game', identity.email, 'ledger', city.world.id, offset],
    queryFn: () => api.ledger(city.world.id, offset), enabled: showLedger, refetchInterval: showLedger ? 5000 : false});
  return <section className="panel"><button className="secondary" aria-expanded={showLedger} onClick={() => setShowLedger(value => !value)}>{t('resourceLedger')}</button>
    {showLedger && <><h2>{t('resourceLedger')}</h2><ErrorNotice error={ledger.error} retry={() => void ledger.refetch()}/>
      {ledger.isPending && <p role="status">{t('waiting')}</p>}
      {ledger.data?.length === 0 && <p>{t('emptyLedger')}</p>}
      <div className="table-scroll"><table><thead><tr><th>{t('worldTime')}</th><th>{t('resource')}</th><th>{t('change')}</th><th>{t('reason')}</th></tr></thead>
        <tbody>{ledger.data?.map(entry => <tr key={entry.id}><td>{gameDate(entry.game_us, i18n.language)}</td><td>{t(`resourcesNames.${entry.resource}`)}</td>
          <td>{entry.delta > 0 ? '+' : ''}{format(entry.delta)}</td><td>{t(`ledgerReasons.${entry.reason}`, {defaultValue: t('other')})}</td></tr>)}</tbody></table></div>
      {ledger.data && <Pagination offset={offset} count={ledger.data.length} size={25} onChange={setOffset}/>}</>}
  </section>;
}