import { expect, test } from 'vitest';
import { parseTradeQuantity, quotePayment } from './marketQuantity';

test('localized trade input and ceiling prices match integer server rules', () => {
  expect(parseTradeQuantity('0,001')).toBe(1);
  expect(parseTradeQuantity('10.125')).toBe(10125);
  expect(quotePayment(1, 1)).toBe(1);
  expect(quotePayment(1001, 123)).toBe(124);
  expect(quotePayment(1_000_000_000, 1_000_000_000)).toBe(1_000_000_000_000_000);
  expect(quotePayment(999_999_999, 999_999_999)).toBe(999_999_998_000_001);
  for (let quantity = 1; quantity <= 25; quantity++) for (let price = 1; price <= 25; price++)
    expect(quotePayment(quantity, price)).toBe(Math.ceil(quantity * price / 1000));
});

test('unsupported precision, unsafe bounds and noninteger trade values are rejected', () => {
  for (const text of ['0', '-1', '1e3', '0.0001', '1000000.001']) expect(parseTradeQuantity(text)).toBeNull();
  for (const value of [null, 0, -1, 1.5, NaN, Infinity, 1_000_000_001]) {
    expect(quotePayment(value, 1000)).toBeNull();
    expect(quotePayment(1000, value)).toBeNull();
  }
});
