import type { CoalitionBattleDetail } from '../api/client';

export function coalitionName(report: Pick<CoalitionBattleDetail, 'formation_names' | 'formation_kinds'>,
  id: string, translate: (key: string) => string): string {
  if (report.formation_kinds?.[id] === 'garrison') return translate('militaryUI.garrison');
  return report.formation_names[id] ?? translate('expeditionUI.opponent');
}
