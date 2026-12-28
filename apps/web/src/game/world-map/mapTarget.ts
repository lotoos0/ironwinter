import { tileKey, type Point } from './mapGeometry';

export function mapKey(email: string, world: string, viewport: {x: number | null; y: number | null; size: number}) {
  return ['game', email, 'map', world, viewport] as const;
}

export function sameMap(previous: readonly unknown[] | undefined, current: ReturnType<typeof mapKey>) {
  return previous !== undefined && current.slice(0, 4).every((part, i) => previous[i] === part);
}

export function selectedTile<T extends Point>(tiles: T[], key: string, placeholder: boolean) {
  return placeholder ? undefined : tiles.find(tile => tileKey(tile) === key);
}

export function matchesQuote(quote: { army_id: string; target: Point } | undefined,
  armyId: string | undefined, target: Point) {
  return !!quote && quote.army_id === armyId && tileKey(quote.target) === tileKey(target);
}
