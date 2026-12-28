import { expect, it } from 'vitest';
import { QueryClient, QueryObserver } from '@tanstack/react-query';
import { mapKey, matchesQuote, sameMap, selectedTile } from './mapTarget';
import { centered, tileKey } from './mapGeometry';

const a = {x:10,y:15}, b = {x:220,y:245};
const key = (point: typeof a) => mapKey('player','world',centered(256,16,point));

it('never substitutes the first tile or home for an absent selection', () => {
  expect(selectedTile([a,b],tileKey(b),false)).toBe(b);
  expect(selectedTile([b,a],tileKey(b),false)).toBe(b);
  expect(selectedTile([a],tileKey(b),false)).toBeUndefined();
  expect(selectedTile([b],tileKey(b),true)).toBeUndefined();
});

it('rejects another target or army after a quote', () => {
  const quote = {army_id:'one',target:a};
  expect(matchesQuote(quote,'one',a)).toBe(true);
  expect(matchesQuote(quote,'one',b)).toBe(false);
  expect(matchesQuote(quote,'two',a)).toBe(false);
  expect(matchesQuote(undefined,'one',a)).toBe(false);
});

it('isolates cached and placeholder data by account and world', () => {
  expect(sameMap(key(a),key(b))).toBe(true);
  expect(sameMap(key(a),mapKey('other','world',key(b)[4]))).toBe(false);
  expect(sameMap(key(a),mapKey('player','other',key(b)[4]))).toBe(false);
});

it('keeps the latest inspection when the earlier response arrives last', async () => {
  const client = new QueryClient();
  let resolve!: (tiles: typeof a[]) => void;
  const slow = new Promise<typeof a[]>(done => { resolve = done; });
  const first = client.fetchQuery({queryKey:key(a),queryFn:()=>slow});
  const observer = new QueryObserver(client,{queryKey:key(a),enabled:false});
  const unsubscribe = observer.subscribe(()=>{});
  try {
    observer.setOptions({queryKey:key(b),enabled:false});
    await client.fetchQuery({queryKey:key(b),queryFn:async()=>[b]});
    resolve([a]);
    await first;
    expect(observer.getCurrentResult().data).toEqual([b]);
    expect(client.getQueryData(key(a))).toEqual([a]);
  } finally {
    unsubscribe();
    client.clear();
  }
});
