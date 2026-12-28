import type {City} from '../../api/client';

export function makeAmountFormatter(city: City, language: string) {
  return (amount: number) => new Intl.NumberFormat(language, {maximumFractionDigits: 3}).format(amount / city.quantity_scale);
}