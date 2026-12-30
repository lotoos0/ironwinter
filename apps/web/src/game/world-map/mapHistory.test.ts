import { expect, it, vi } from 'vitest';
import type { Application, Graphics } from 'pixi.js';
import type { WorldMap } from '../../api/client';
import { createMapLayers } from './mapLayers';
import type { TerrainBaker } from './terrainBaker';
import {
  BIOME_PRIORITY, contrastRatio, historicalMarkerOutlineColor, markerOutlineColor, terrainBackgroundTone,
} from './terrainLogic';

class Recorder {
  commands: unknown[][] = [];
  private add(name: string, args: unknown[]) { this.commands.push([name, ...args]); return this; }
  clear() { this.commands = []; this.clears++; return this; }
  clears = 0;
  rect(...a: unknown[]) { return this.add('rect', a); }
  circle(...a: unknown[]) { return this.add('circle', a); }
  poly(...a: unknown[]) { return this.add('poly', a); }
  moveTo(...a: unknown[]) { return this.add('moveTo', a); }
  lineTo(...a: unknown[]) { return this.add('lineTo', a); }
  fill(...a: unknown[]) { return this.add('fill', a); }
  stroke(...a: unknown[]) { return this.add('stroke', a); }
}

type Visibility = 'visible' | 'explored' | 'unknown';
function tile(x: number, visibility: Visibility, kind: 'resource' | 'city' | 'outpost' | 'active' | 'ruins' | 'none', terrain = 'iron_mountains') {
  return {
    x, y: 0, observed_us: 100, visibility,
    intel: {
      terrain,
      resource: kind === 'resource' ? 'coal' : null,
      city: kind === 'city' ? { city_id: 'c', name: 'City', faction: 'f' } : null,
      outpost: kind === 'outpost' ? { id: 'o' } : null,
      camp: kind === 'active' || kind === 'ruins' ? { phase: kind } : null,
    },
  };
}
function data(...tiles: ReturnType<typeof tile>[]): WorldMap {
  return { tiles: structuredClone(tiles) } as unknown as WorldMap;
}
function setup() {
  const layers: Recorder[] = [];
  const app = { stage: { addChild: (l: Recorder) => { layers.push(l); return l; } }, render: vi.fn() };
  const baker = {
    artKey: 'frozen_plains,iron_mountains+masks', active: true,
    texturedBiomes: new Set(['frozen_plains', 'iron_mountains']), resolution: 1,
    bake: vi.fn(), invalidate: vi.fn(), dispose: vi.fn(),
  };
  const draw = createMapLayers(app as unknown as Application, Recorder as unknown as typeof Graphics, baker as unknown as TerrainBaker);
  const [terrain, objects, fog, history, selection] = layers;
  return { draw, layers, terrain, objects, fog, history, selection, baker, app, clears: () => layers.map(l => l.clears) };
}

it('draws current markers below the fog and historical markers above it, never unknown markers', () => {
  const s = setup();
  expect(s.layers).toEqual([s.terrain, s.objects, s.fog, s.history, s.selection]);
  s.draw(data(
    tile(0, 'visible', 'resource'),
    tile(1, 'explored', 'city'),
    tile(2, 'unknown', 'city'),
    tile(3, 'unknown', 'resource'),
    tile(4, 'unknown', 'outpost'),
    tile(5, 'unknown', 'active'),
    tile(6, 'explored', 'outpost'),
    tile(7, 'explored', 'active'),
  ), '');
  expect(s.objects.commands.filter(c => c[0] === 'circle')).toEqual([['circle', 96 * .78, 96 * .22, 96 * .08]]);
  expect(s.objects.commands.filter(c => c[0] !== 'circle')).toEqual([
    ['fill', 0xd4b080], ['stroke', { color: 0xe6f0f7, width: 2 }],
  ]);
  expect(s.history.commands.filter(c => ['rect', 'circle', 'poly'].includes(c[0] as string))).toEqual([
    ['rect', 96 + 96 * .25, 96 * .3, 96 * .5, 96 * .45],
    ['rect', 6 * 96 + 96 * .3, 96 * .45, 96 * .4, 96 * .3],
    ['poly', [7 * 96 + 96 * .5, 96 * .15, 7 * 96 + 96 * .85, 96 * .5, 7 * 96 + 96 * .5, 96 * .85, 7 * 96 + 96 * .15, 96 * .5, 7 * 96 + 96 * .5, 96 * .15]],
  ]);
  expect(s.history.commands.filter(c => c[0] === 'fill')).toEqual([]);
  expect(s.fog.commands.filter(c => c[0] === 'rect')).toHaveLength(3);
});

it.each([
  ['resource', 'circle'], ['city', 'rect'], ['outpost', 'rect'], ['active', 'poly'], ['ruins', 'poly'],
] as const)('moves a %s between current and historical layers and removes it when unknown', (kind, shape) => {
  const s = setup();
  const count = (l: Recorder) => l.commands.filter(c => c[0] === shape).length;
  s.draw(data(tile(0, 'visible', kind)), '');
  expect([count(s.objects), count(s.history)]).toEqual([1, 0]);
  const visibleFill = s.objects.commands.filter(c => c[0] === 'fill');
  expect(visibleFill).toHaveLength(1);

  s.draw(data(tile(0, 'explored', kind)), '');
  expect([count(s.objects), count(s.history)]).toEqual([0, 1]);
  const historicalFill = s.history.commands.filter(c => c[0] === 'fill');
  expect(historicalFill).toEqual(kind === 'ruins' ? [['fill', { color: 0x718797, alpha: .65 }]] : []);
  expect(s.history.commands.filter(c => c[0] === 'stroke').every(c => (c[1] as { color: number }).color === 0xe6f0f7)).toBe(true);

  s.draw(data(tile(0, 'visible', kind)), '');
  expect([count(s.objects), count(s.history)]).toEqual([1, 0]);

  s.draw(data(tile(0, 'unknown', kind)), '');
  expect(s.objects.commands).toEqual([]);
  expect(s.history.commands).toEqual([]);
  expect(s.fog.commands).toEqual([]);
});

it('redraws only marker layers affected by a transition and skips needless redraws', () => {
  const s = setup();
  const initial = data(tile(0, 'visible', 'none'), tile(1, 'explored', 'city'), tile(2, 'visible', 'resource'));
  s.draw(initial, '0,0');
  expect(s.baker.bake).toHaveBeenCalledTimes(1);
  const start = s.clears();
  const renders = s.app.render.mock.calls.length;

  s.draw(initial, '1,0');
  expect(s.clears()).toEqual([start[0], start[1], start[2], start[3], start[4] + 1]);
  const afterSelection = s.clears();
  const refresh = data(...(initial.tiles as unknown as ReturnType<typeof tile>[]).reverse());
  refresh.tiles[0].observed_us = 999;
  s.draw(refresh, '1,0');
  expect(s.clears()).toEqual(afterSelection);
  expect(s.app.render.mock.calls.length).toBe(renders + 1);
  expect(s.baker.bake).toHaveBeenCalledTimes(1);

  s.draw(data(tile(0, 'explored', 'none'), tile(1, 'explored', 'city'), tile(2, 'visible', 'resource')), '1,0');
  expect(s.clears()).toEqual([start[0], start[1], start[2] + 1, start[3], start[4] + 1]);

  s.draw(data(tile(0, 'explored', 'none'), tile(1, 'explored', 'city'), tile(2, 'explored', 'resource')), '1,0');
  expect(s.clears()).toEqual([start[0], start[1] + 1, start[2] + 2, start[3] + 1, start[4] + 1]);
  expect(s.baker.bake).toHaveBeenCalledTimes(1);
});

it.each([false, true])('keeps every biome outline at least 3:1 in visible and fogged states (textured=%s)', textured => {
  const biomes = new Set(textured ? ['frozen_plains', 'iron_mountains'] : []);
  expect(BIOME_PRIORITY).toHaveLength(6);
  for (const biome of BIOME_PRIORITY) {
    const tone = terrainBackgroundTone(biome, biomes);
    expect(contrastRatio(markerOutlineColor(biome, biomes), tone), biome + ' visible').toBeGreaterThanOrEqual(3);
    const fogged = [16, 8, 0].reduce((out, shift) => {
      const blended = Math.round((((tone >> shift) & 255) + ((0x10171e >> shift) & 255)) / 2);
      return out | (blended << shift);
    }, 0);
    const outline = historicalMarkerOutlineColor(biome, biomes);
    expect(contrastRatio(outline, fogged), biome + ' explored').toBeGreaterThanOrEqual(3);

  }
  for (const biome of BIOME_PRIORITY) {
    const layers: Recorder[] = [];
    const app = { stage: { addChild: (l: Recorder) => { layers.push(l); return l; } }, render: vi.fn() };
    const baker = textured ? {
      artKey: 'art', active: true, texturedBiomes: biomes, resolution: 1,
      bake: vi.fn(), invalidate: vi.fn(), dispose: vi.fn(),
    } as unknown as TerrainBaker : undefined;
    const draw = createMapLayers(app as unknown as Application, Recorder as unknown as typeof Graphics, baker);
    draw(data(tile(0, 'visible', 'outpost', biome), tile(1, 'explored', 'outpost', biome)), '');
    const historical = layers[3].commands.filter(c => c[0] === 'stroke').map(c => (c[1] as { color: number }).color);
    expect(historical).toEqual([historicalMarkerOutlineColor(biome, biomes), historicalMarkerOutlineColor(biome, biomes)]);
    const strokes = layers[1].commands.filter(c => c[0] === 'stroke');
    expect(strokes).toHaveLength(2);
    for (const stroke of strokes) {
      expect(contrastRatio((stroke[1] as { color: number }).color, terrainBackgroundTone(biome, biomes)), biome + ' flag').toBeGreaterThanOrEqual(3);
    }
  }
});
