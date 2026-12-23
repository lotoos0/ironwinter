// Temporary comment for the INFRA-01B frontend-only CI check. Not intended for merging.
/** Parse positive milli-unit input exactly, accepting either localized decimal separator. */
export function parseQuantity(text: string): number | null {
  const match = /^(\d+)(?:[.,](\d{1,3}))?$/.exec(text.trim());
  if (!match) return null;
  const value = Number(match[1]) * 1000 + Number((match[2] || '').padEnd(3, '0'));
  return Number.isSafeInteger(value) && value > 0 ? value : null;
}
