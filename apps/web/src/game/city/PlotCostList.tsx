import {useTranslation} from 'react-i18next';
import {ResourceIcon, type ResourceKey} from '../../design-system';

export function PlotCostList({cost, balances, format, showIcons}: {
  cost: Record<string, number>;
  balances: Record<string, number>;
  format: (amount: number) => string;
  showIcons: boolean;
}) {
  const {t} = useTranslation();
  return <dl className={'cost-list' + (showIcons ? ' trial-cost-list' : '')}>
    {Object.entries(cost).map(([resource, amount]) => {
      const key = resource as ResourceKey;
      const shortage = balances[resource] < amount;
      return <div key={resource}>
        <dt>
          {showIcons && <span className="trial-cost-icon" aria-hidden="true">
            <ResourceIcon name={key} size={32} alt=""/>
          </span>}
          {t(`resourcesNames.${resource}`)}
        </dt>
        <dd {...(shortage ? {className: 'shortage'} : {})}>{format(amount)}</dd>
      </div>;
    })}
  </dl>;
}