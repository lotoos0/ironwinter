import type { Viewport } from './mapGeometry';

export const BIOME_PRIORITY = [
  'frozen_plains',
  'frozen_lakes',
  'thermal_valleys',
  'dead_cities',
  'black_forest',
  'iron_mountains',
] as const;

export const FLAT_BIOME_COLORS: Record<string, number> = {
  frozen_plains: 0x516977,
  iron_mountains: 0x303e48,
  dead_cities: 0x665d53,
  black_forest: 0x253e3b,
  frozen_lakes: 0x427b91,
  thermal_valleys: 0x7b5b40,
};

// Target average tones of the textured biome bases (from the accepted UI-04E.0 spec).
export const TEXTURED_BIOME_TONES: Record<string, number> = {
  frozen_plains: 0xa9bcc9,
  iron_mountains: 0x4b5a66,
};

export const UNKNOWN_COLOR = 0x111b23;
export const DARK_OUTLINE = 0x10171e;
export const LIGHT_OUTLINE = 0xe6f0f7;
export const FOG_COLOR = 0x10171e;
export const FOG_ALPHA = 0.5;

export const BASE_PERIOD_TILES = 8;
export const BASE_TILE_PIXELS = 128;
export const MASK_PITCH = 128;
export const MASK_PAD = 4;
export const MASK_CONTENT = 120;

export interface TerrainUrls {
  biomes: Partial<Record<string, string>>;
  masks?: string;
}

const BIOME_FILE_RE = /(?:^|\/)([a-z_]+)--base--1024\.webp$/;
const MASK_FILE_RE = /(?:^|\/)terrain-masks--512\.webp$/;

export function resolveTerrainUrls(globMap: Record<string, string>): TerrainUrls {
  const biomes: Partial<Record<string, string>> = {};
  let masks: string | undefined;
  for (const [path, url] of Object.entries(globMap)) {
    if (!url) continue;
    if (MASK_FILE_RE.test(path)) {
      masks = url;
      continue;
    }
    const match = BIOME_FILE_RE.exec(path);
    if (match) biomes[match[1]] = url;
  }
  return { biomes, masks };
}

/** Positive modulo for anchoring world coordinates to the 8-tile texture period. */
export function worldPhase(coord: number, period = BASE_PERIOD_TILES): number {
  return ((coord % period) + period) % period;
}

export function textureTransform(view: Viewport, mapPixels: number) {
  const cell = mapPixels / view.size;
  return {
    scale: cell / BASE_TILE_PIXELS,
    offsetX: -worldPhase(view.x) * cell,
    offsetY: -worldPhase(view.y) * cell,
  };
}

/**
 * Computes the 4-bit corner mask index (TL=1, TR=2, BR=4, BL=8) for one higher biome
 * at corner (cx, cy) in viewport coordinates (0..view.size).
 *
 * Unknown or missing neighbours never expose hidden data: they adopt the biome
 * membership of adjacent known tiles in the same corner so edges never leak
 * unknown terrain or curl artificially at viewport/world borders.
 */
export function cornerMaskIndex(
  biome: string,
  cx: number,
  cy: number,
  view: Viewport,
  getKnownTerrain: (x: number, y: number) => string | undefined,
): number {
  // Quadrants: 0 TL, 1 TR, 2 BR, 3 BL
  const raw = [
    getKnownTerrain(view.x + cx - 1, view.y + cy - 1),
    getKnownTerrain(view.x + cx, view.y + cy - 1),
    getKnownTerrain(view.x + cx, view.y + cy),
    getKnownTerrain(view.x + cx - 1, view.y + cy),
  ];

  let anyMatch = false;
  for (let q = 0; q < 4; q++) {
    if (raw[q] === biome) {
      anyMatch = true;
      break;
    }
  }
  if (!anyMatch) return 0;

  let bits = 0;
  for (let q = 0; q < 4; q++) {
    let present: boolean;
    if (raw[q] !== undefined) {
      present = raw[q] === biome;
    } else {
      const h = raw[q ^ 1];
      const v = raw[q ^ 3];
      if (h !== undefined || v !== undefined) {
        present = h === biome || v === biome;
      } else {
        present = raw[q ^ 2] === biome;
      }
    }
    if (present) bits |= 1 << q;
  }
  return bits;
}

/**
 * Value-equality key for terrain baking. Depends strictly on viewport, known tile
 * positions & biomes, loaded texture availability, and render resolution.
 * Independent of selection, fog (visible vs explored), markers, observed_us, and tile order.
 */
export function terrainRebuildKey(
  view: Viewport,
  getKnownTerrain: (x: number, y: number) => string | undefined,
  artKey: string,
  resolution: number,
): string {
  const parts: string[] = [
    view.x + ',' + view.y + ',' + view.size,
    artKey,
    String(resolution),
  ];
  for (let dy = 0; dy < view.size; dy++) {
    for (let dx = 0; dx < view.size; dx++) {
      parts.push(getKnownTerrain(view.x + dx, view.y + dy) ?? '');
    }
  }
  return parts.join('|');
}

function srgbChannel(byte: number): number {
  const c = byte / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function relativeLuminance(hex: number): number {
  const r = srgbChannel((hex >> 16) & 0xff);
  const g = srgbChannel((hex >> 8) & 0xff);
  const b = srgbChannel(hex & 0xff);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastRatio(hexA: number, hexB: number): number {
  const la = relativeLuminance(hexA);
  const lb = relativeLuminance(hexB);
  const hi = Math.max(la, lb);
  const lo = Math.min(la, lb);
  return (hi + 0.05) / (lo + 0.05);
}

export function terrainBackgroundTone(terrain: string | undefined, texturedBiomes?: ReadonlySet<string>): number {
  if (!terrain) return UNKNOWN_COLOR;
  if (texturedBiomes?.has(terrain) && TEXTURED_BIOME_TONES[terrain] !== undefined) {
    return TEXTURED_BIOME_TONES[terrain];
  }
  return FLAT_BIOME_COLORS[terrain] ?? UNKNOWN_COLOR;
}

/**
 * Picks a dark (#10171E) outline for light terrain tones and a light (#E6F0F7) outline
 * for dark terrain tones.
 */
export function markerOutlineColor(
  terrain: string | undefined,
  texturedBiomes?: ReadonlySet<string>,
): number {
  const bg = terrainBackgroundTone(terrain, texturedBiomes);
  const darkVsBg = contrastRatio(DARK_OUTLINE, bg);
  const lightVsBg = contrastRatio(LIGHT_OUTLINE, bg);
  if (darkVsBg >= 3) return DARK_OUTLINE;
  return lightVsBg >= darkVsBg ? LIGHT_OUTLINE : DARK_OUTLINE;
}

/** Outline for a historical marker drawn above the fog, against the fogged terrain tone. */
export function historicalMarkerOutlineColor(
  terrain: string | undefined,
  texturedBiomes?: ReadonlySet<string>,
): number {
  const tone = terrainBackgroundTone(terrain, texturedBiomes);
  let fogged = 0;
  for (const shift of [16, 8, 0]) {
    const channel = ((tone >> shift) & 255) * (1 - FOG_ALPHA) + ((FOG_COLOR >> shift) & 255) * FOG_ALPHA;
    fogged |= Math.round(channel) << shift;
  }
  return contrastRatio(LIGHT_OUTLINE, fogged) >= contrastRatio(DARK_OUTLINE, fogged) ? LIGHT_OUTLINE : DARK_OUTLINE;
}
