import { expect, test } from 'vitest';
import { parseSupplyGoods } from './supplyQuantity';

test('optional food and fuel preserve exact localized milli quantities and authored aggregate limit', () => {
  expect(parseSupplyGoods('1,125', '0', 2000)).toEqual({ food: 1125, fuel: 0 });
  expect(parseSupplyGoods('', '0.875', 2000)).toEqual({ food: 0, fuel: 875 });
  expect(parseSupplyGoods('1.125', '0,875', 2000)).toEqual({ food: 1125, fuel: 875 });
  expect(parseSupplyGoods('0,000', '0.001', 2000)).toEqual({ food: 0, fuel: 1 });
});

test('zero-only, ambiguous, excessive, unsafe or over-limit field cargo cannot enable dispatch', () => {
  for (const [food, fuel] of [['', '0'], ['0', '0.000'], ['-1', '1'], ['1e2', '0'], ['0.0001', '0'],
    ['1.001', '1'], ['9007199254740992', '0'], ['1,234.5', '0']])
    expect(parseSupplyGoods(food, fuel, 2000), `${food}/${fuel}`).toBeNull();
});
