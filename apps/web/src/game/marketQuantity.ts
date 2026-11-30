import { parseQuantity } from './quantity';

export const MAX_TRADE_MILLI = 1_000_000_000;

export function parseTradeQuantity(text: string): number | null {
  const amount = parseQuantity(text);
  return amount !== null && amount <= MAX_TRADE_MILLI ? amount : null;
}

export function quotePayment(quantity: number | null, price: number | null): number | null {
  if (quantity === null || price === null || !Number.isSafeInteger(quantity) || !Number.isSafeInteger(price)
      || quantity < 1 || price < 1 || quantity > MAX_TRADE_MILLI || price > MAX_TRADE_MILLI) return null;
  // The intermediate product exceeds Number's exact range; the final payment does not.
  return Number((BigInt(quantity) * BigInt(price) + 999n) / 1000n);
}
