import { useTranslation } from 'react-i18next';
import type { components } from '../api/schema';

export function TravelEffects({ effects, heading }: { effects?: components['schemas']['TravelModifiers']; heading?: string }) {
  const { t, i18n } = useTranslation();
  const keys = [
    ['cargo_permille', 'mission_cargo_permille', 10],
    ['fuel_reduction_permille', 'mission_fuel_reduction_permille', 10],
    ['speed_permille', 'mission_speed_permille', 10],
    ['vision_tiles', 'mission_vision_tiles', 1],
    ['frost_resistance', 'mission_frost_resistance', 1],
  ] as const;
  if (!effects || !keys.some(([key]) => (effects[key] ?? 0) !== 0)) return null;
  return <div className="notice"><p>{heading || t('missionUI.frozenEffects')}</p><ul>
    {keys.filter(([key]) => (effects[key] ?? 0) !== 0).map(([key, label, divisor]) =>
      <li key={key}>{t(`researchModifiers.${label}`, { value: key === 'speed_permille' ? new Intl.NumberFormat(i18n.language, { signDisplay: 'always' }).format((effects[key] ?? 0) / divisor) : (effects[key] ?? 0) / divisor })}</li>)}
  </ul></div>;
}
