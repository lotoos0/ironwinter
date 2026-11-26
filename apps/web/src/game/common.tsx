import { useTranslation } from 'react-i18next';
import { ApiError } from '../api/client';

export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  const { t } = useTranslation();
  if (!error) return null;
  const code = error instanceof ApiError ? error.code : 'failed';
  return <div className="notice error" role="alert"><p>{t(`errors.${code}`, { defaultValue: t('failed') })}</p>
    {retry && <button className="secondary" onClick={retry}>{t('retry')}</button>}</div>;
}

export function Pagination({ offset, count, size, onChange }: {
  offset: number; count: number; size: number; onChange: (offset: number) => void;
}) {
  const { t } = useTranslation();
  return <div className="pagination"><button className="secondary" disabled={offset === 0}
    onClick={() => onChange(Math.max(0, offset - size))}>{t('previous')}</button>
    <span>{t('page', { number: Math.floor(offset / size) + 1 })}</span>
    <button className="secondary" disabled={count < size} onClick={() => onChange(offset + size)}>{t('next')}</button></div>;
}

export function gameDate(gameUs: number, language: string) {
  return new Intl.DateTimeFormat(language, { dateStyle: 'medium', timeStyle: 'medium', timeZone: 'UTC' })
    .format(new Date(Date.UTC(1952, 0, 1) + Math.floor(gameUs / 1000)));
}

export function duration(us: number) {
  const seconds = Math.max(0, Math.ceil(us / 1_000_000));
  return `${Math.floor(seconds / 3600).toString().padStart(2, '0')}:${Math.floor(seconds / 60 % 60).toString().padStart(2, '0')}:${(seconds % 60).toString().padStart(2, '0')}`;
}
