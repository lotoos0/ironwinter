import { useTranslation } from 'react-i18next';
import type { components } from '../api/schema';

export function FactionEffects({ profile }: { profile?: components['schemas']['FactionRules'] | null }) {
  const { t, i18n } = useTranslation();
  if (!profile) return null;
  const fields = [
    ['insulation_centi', 0, 100, 1], ['research_speed_permille', 0, 10, 1],
    ['recruitment_cost_permille', 0, 10, 1], ['stationed_fuel_reduction_permille', 0, 10, -1],
    ['mission_cargo_permille', 0, 10, 1], ['mission_speed_permille', 0, 10, 1],
    ['mission_fuel_reduction_permille', 0, 10, -1], ['frost_resistance', 0, 1, 1],
    ['armor_permille', 1000, 10, 1], ['infantry_attack_permille', 1000, 10, 1],
    ['morale_loss_permille', 1000, 10, 1],
  ] as const;
  const format = (value: number) => new Intl.NumberFormat(i18n.language, { signDisplay: 'always', maximumFractionDigits: 2 }).format(value);
  return <section className="notice"><h3>{t('factionUI.effects')}</h3><ul>
    {Object.entries(profile.output_permille ?? {}).map(([resource, value]) => <li key={resource}>
      {t('factionUI.output', { resource: t(`resourcesNames.${resource}`), value: format(value / 10) })}</li>)}
    {fields.filter(([key, baseline]) => (profile[key] ?? baseline) !== baseline).map(([key, baseline, divisor, sign]) =>
      <li key={key}>{t(`factionEffects.${key}`, { value: format(((profile[key] ?? baseline) - baseline) * sign / divisor) })}</li>)}
  </ul></section>;
}
