import { describe, expect, it } from 'vitest';
import {
  DARK_OUTLINE,
  LIGHT_OUTLINE,
  contrastRatio,
  cornerMaskIndex,
  markerOutlineColor,
  resolveTerrainUrls,
  terrainBackgroundTone,
  terrainRebuildKey,
  textureTransform,
  worldPhase,
} from './terrainLogic';

describe('resolveTerrainUrls (complete, partial and empty packs)', () => {
  it('parses complete pack', () => {
    const urls = resolveTerrainUrls({
      './terrain/frozen_plains--base--1024.webp': '/a.webp',
      './terrain/iron_mountains--base--1024.webp': '/b.webp',
      './terrain/terrain-masks--512.webp': '/m.webp',
    });
    expect(urls).toEqual({
      biomes: { frozen_plains: '/a.webp', iron_mountains: '/b.webp' },
      masks: '/m.webp',
    });
  });

  it('handles any partial pack with one or two files missing', () => {
    expect(resolveTerrainUrls({ './terrain/frozen_plains--base--1024.webp': '/a.webp' })).toEqual({
      biomes: { frozen_plains: '/a.webp' },
      masks: undefined,
    });
    expect(resolveTerrainUrls({
      './terrain/iron_mountains--base--1024.webp': '/b.webp',
      './terrain/terrain-masks--512.webp': '/m.webp',
    })).toEqual({
      biomes: { iron_mountains: '/b.webp' },
      masks: '/m.webp',
    });
    expect(resolveTerrainUrls({ './terrain/terrain-masks--512.webp': '/m.webp' })).toEqual({
      biomes: {},
      masks: '/m.webp',
    });
  });

  it('handles empty pack', () => {
    expect(resolveTerrainUrls({})).toEqual({ biomes: {}, masks: undefined });
  });
});

describe('worldPhase and textureTransform', () => {
  it('handles positive, zero and negative modulo cleanly', () => {
    expect(worldPhase(0)).toBe(0);
    expect(worldPhase(7)).toBe(7);
    expect(worldPhase(8)).toBe(0);
    expect(worldPhase(255)).toBe(7);
    expect(worldPhase(-1)).toBe(7);
    expect(worldPhase(-8)).toBe(0);
    expect(worldPhase(-9)).toBe(7);
  });

  it('anchors texture offset and scale to world coordinates across zoom levels', () => {
    expect(textureTransform({ x: 3, y: 11, size: 16 }, 768)).toEqual({
      scale: 48 / 128,
      offsetX: -3 * 48,
      offsetY: -3 * 48,
    });
    expect(textureTransform({ x: -1, y: 0, size: 8 }, 768)).toEqual({
      scale: 96 / 128,
      offsetX: -7 * 96,
      offsetY: -0,
    });
    expect(textureTransform({ x: 16, y: 24, size: 32 }, 768)).toEqual({
      scale: 24 / 128,
      offsetX: -0,
      offsetY: -0,
    });
  });
});

describe('cornerMaskIndex', () => {
  const view = { x: 10, y: 20, size: 8 };
  const makeGrid = (cells: Record<string, string>) => (x: number, y: number) => cells[`${x},${y}`];

  it('computes all 16 bit combinations for known tiles (TL=1, TR=2, BR=4, BL=8)', () => {
    for (let bits = 0; bits < 16; bits++) {
      const cells: Record<string, string> = {
        '10,20': (bits & 1) ? 'iron_mountains' : 'frozen_plains',
        '11,20': (bits & 2) ? 'iron_mountains' : 'frozen_plains',
        '11,21': (bits & 4) ? 'iron_mountains' : 'frozen_plains',
        '10,21': (bits & 8) ? 'iron_mountains' : 'frozen_plains',
      };
      expect(cornerMaskIndex('iron_mountains', 1, 1, view, makeGrid(cells))).toBe(bits);
    }
  });

  it('treats unknown and missing neighbours as matching adjacent known tiles without leaking hidden data', () => {
    // Straight horizontal edge meeting the left viewport border (TL and BL missing)
    const borderCells = { '10,20': 'iron_mountains', '10,21': 'frozen_plains' };
    expect(cornerMaskIndex('iron_mountains', 0, 1, view, makeGrid(borderCells))).toBe(3);

    // Single known mountain tile surrounded by 3 unknown/missing tiles -> full mask 15 (unknowns covered opaque last)
    expect(cornerMaskIndex('iron_mountains', 1, 1, view, makeGrid({ '10,20': 'iron_mountains' }))).toBe(15);

    // All 4 tiles unknown -> 0
    expect(cornerMaskIndex('iron_mountains', 1, 1, view, makeGrid({}))).toBe(0);

    // Known plains next to unknown tiles -> 0 regardless of what hidden terrain might exist on unknown tiles
    const knownOnly = (hiddenTerrain: string) => (x: number, y: number) => {
      if (x === 10 && y === 20) return 'frozen_plains';
      // Unknown tiles always return undefined from getKnownTerrain
      void hiddenTerrain;
      return undefined;
    };
    expect(cornerMaskIndex('iron_mountains', 1, 1, view, knownOnly('iron_mountains'))).toBe(0);
    expect(cornerMaskIndex('iron_mountains', 1, 1, view, knownOnly('frozen_plains'))).toBe(0);
  });
});

describe('terrainRebuildKey', () => {
  const view = { x: 0, y: 0, size: 2 };
  const base = (x: number, y: number) => (x === 0 && y === 0 ? 'iron_mountains' : 'frozen_plains');

  it('is equal for identical visual terrain data and changes on any terrain-visual change', () => {
    const k1 = terrainRebuildKey(view, base, 'frozen_plains,iron_mountains+masks', 1);
    const k2 = terrainRebuildKey({ x: 0, y: 0, size: 2 }, base, 'frozen_plains,iron_mountains+masks', 1);
    expect(k1).toBe(k2);

    // Viewport pan changes key
    expect(terrainRebuildKey({ x: 1, y: 0, size: 2 }, base, 'frozen_plains,iron_mountains+masks', 1)).not.toBe(k1);
    // Art availability changes key
    expect(terrainRebuildKey(view, base, 'none', 1)).not.toBe(k1);
    // DPR / resolution changes key
    expect(terrainRebuildKey(view, base, 'frozen_plains,iron_mountains+masks', 2)).not.toBe(k1);
    // Unknown <-> known changes key
    const withUnknown = (x: number, y: number) => (x === 0 && y === 0 ? undefined : 'frozen_plains');
    expect(terrainRebuildKey(view, withUnknown, 'frozen_plains,iron_mountains+masks', 1)).not.toBe(k1);
  });
});

describe('markerOutlineColor contrast', () => {
  const textured = new Set(['frozen_plains', 'iron_mountains']);

  it('uses a dark outline on bright snow and a light outline on dark mountains', () => {
    expect(markerOutlineColor('frozen_plains', textured)).toBe(DARK_OUTLINE);
    expect(markerOutlineColor('iron_mountains', textured)).toBe(LIGHT_OUTLINE);
    for (const biome of ['frozen_plains', 'iron_mountains']) {
      const bg = terrainBackgroundTone(biome, textured);
      expect(contrastRatio(markerOutlineColor(biome, textured), bg), biome).toBeGreaterThanOrEqual(3);
    }
  });
});
