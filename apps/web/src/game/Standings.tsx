import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api } from '../api/client';
import { ErrorNotice, Pagination } from './common';

const categories = ['territory', 'holdings', 'military', 'economy', 'research'] as const;

export function Standings({ world, email, archived }: { world: string; email: string; archived: boolean }) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [alliance, setAlliance] = useState(false);
  const [open, setOpen] = useState(false);
  const title = t(archived ? 'standings.final' : 'standings.title');
  const query = useQuery({ queryKey: ['game', email, 'standings', world, alliance, offset, archived],
    queryFn: () => api.standings(world, alliance, offset), enabled: open });
  const format = new Intl.NumberFormat(i18n.language);
  return <section className="panel" aria-label={title}>
    <button className="secondary" aria-expanded={open} onClick={() => setOpen(!open)}>
      {title}
    </button>
    {open && <>
      <label>{t('standings.scope')}<select value={alliance ? 'alliance' : 'city'} onChange={event => {
        setAlliance(event.target.value === 'alliance');
        setOffset(0);
      }}>
        <option value="city">{t('standings.cities')}</option>
        <option value="alliance">{t('standings.alliances')}</option>
      </select></label>
      <ErrorNotice error={query.error} retry={() => void query.refetch()}/>
      {query.isPending && <p role="status">{t('waiting')}</p>}
      {!query.isError && query.data?.length === 0 && <p>{t('standings.empty')}</p>}
      {!query.isError && !!query.data?.length && <div className="table-scroll" tabIndex={0}
        role="region" aria-label={title}>
        <table>
          <thead><tr>
            <th scope="col">{t('standings.place')}</th>
            <th scope="col">{t(alliance ? 'standings.alliance' : 'standings.city')}</th>
            <th scope="col">{t('standings.total')}</th>
            {categories.map(category => <th key={category} scope="col">{t(`standings.${category}`)}</th>)}
          </tr></thead>
          <tbody>{query.data.map(row => <tr key={row.id}>
            <td>{format.format(row.rank)}</td><th scope="row">{row.name}</th>
            <td>{format.format(row.score)}</td>
            {categories.map(category => <td key={category}>{format.format(row.breakdown[category])}</td>)}
          </tr>)}</tbody>
        </table>
      </div>}
      {!query.isError && query.data && (offset > 0 || query.data.length === 25) &&
        <Pagination offset={offset} count={query.data.length} size={25} onChange={setOffset}/>}
    </>}
  </section>;
}
