import { expect, test } from 'vitest';
import { parseQuantity } from './quantity';

test('resource input preserves exact milli-units in PL/EN without floating-point rounding', () => {
  expect(parseQuantity('100.125')).toBe(100125);
  expect(parseQuantity('100,125')).toBe(100125);
  expect(parseQuantity('0.001')).toBe(1);
  expect(parseQuantity('0,01')).toBe(10);
  expect(parseQuantity('20000')).toBe(20000000);
});

test('ambiguous exponent, excessive precision, nonpositive and unsafe input is rejected', () => {
  for (const text of ['1.25e2', '0.0001', '-10', '0', '0.000', 'NaN', 'Infinity', '1,234.5', '9007199254740992'])
    expect(parseQuantity(text), text).toBeNull();
});
