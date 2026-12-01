import { parseQuantity } from './quantity';

/** Optional zero quantities share the existing exact PL/EN milli parser. */
export function parseSupplyGoods(food: string, fuel: string, maximum: number): { food: number; fuel: number } | null {
  const optional = (text: string) => text.trim() === '' || /^0+(?:[.,]0{1,3})?$/.test(text.trim()) ? 0 : parseQuantity(text);
  const ration = optional(food), petrol = optional(fuel);
  if (!Number.isSafeInteger(maximum) || maximum < 1 || ration === null || petrol === null
    || ration + petrol === 0 || ration + petrol > maximum) return null;
  return { food: ration, fuel: petrol };
}
