import type { Application, Graphics } from 'pixi.js';
import type { WorldMap } from '../../api/client';
import { extent, tileKey, type Viewport } from './mapGeometry';
import type { TerrainBaker } from './terrainBaker';
import {
  DARK_OUTLINE,
  FLAT_BIOME_COLORS,
  UNKNOWN_COLOR,
  contrastRatio,
  markerOutlineColor,
  terrainBackgroundTone,
  terrainRebuildKey,
} from './terrainLogic';

export const MAP_PIXELS = 768;

// Keep only what the renderer can actually show. No live lookup for explored contacts.
function visual(tile: WorldMap['tiles'][number]) {
  const intel = tile.visibility === 'unknown' ? null : tile.intel;
  return {
    x: tile.x, y: tile.y, terrain: intel?.terrain,
    resource: !!intel?.resource, city: !!intel?.city, outpost: !!intel?.outpost,
    camp: intel?.camp ? (intel.camp.phase === 'ruins' ? 'ruins' : 'active') : null,
    fog: !!intel && tile.visibility === 'explored',
  };
}

type Visual = ReturnType<typeof visual>;

function drawBiomeSymbol(shape: Graphics, terrain: string, x: number, y: number, cell: number) {
  if (terrain === 'iron_mountains') shape.poly([x+cell*.15,y+cell*.8,x+cell*.5,y+cell*.2,x+cell*.85,y+cell*.8]).fill(0x8c9da6);
  if (terrain === 'black_forest') shape.poly([x+cell*.3,y+cell*.8,x+cell*.5,y+cell*.15,x+cell*.7,y+cell*.8]).fill(0x729a8d);
  if (terrain === 'frozen_lakes') shape.moveTo(x+cell*.15,y+cell*.35).lineTo(x+cell*.6,y+cell*.6).lineTo(x+cell*.8,y+cell*.25).stroke({color:0xb1d6e0,width:2});
  if (terrain === 'dead_cities') shape.rect(x+cell*.25,y+cell*.25,cell*.2,cell*.5).rect(x+cell*.55,y+cell*.4,cell*.2,cell*.35).fill(0x9b8a73);
  if (terrain === 'thermal_valleys') shape.circle(x+cell/2,y+cell/2,cell*.22).fill({color:0xe29b54,alpha:.7});
}

function drawTerrain(
  shape: Graphics,
  { terrain }: Visual,
  x: number,
  y: number,
  cell: number,
  texturedBiomes?: ReadonlySet<string>,
  baked = false,
) {
  if (!baked) {
    shape.rect(x, y, cell, cell).fill(terrain ? FLAT_BIOME_COLORS[terrain] : UNKNOWN_COLOR)
      .stroke({ color: DARK_OUTLINE, width: 1 });
    if (terrain) drawBiomeSymbol(shape, terrain, x, y, cell);
    return;
  }
  // Baked mode: unknown tiles are covered completely last; untextured biomes keep their symbol;
  // strategic grid stays on top of terrain.
  if (!terrain) {
    shape.rect(x, y, cell, cell).fill(UNKNOWN_COLOR).stroke({ color: DARK_OUTLINE, width: 1 });
    return;
  }
  if (!texturedBiomes?.has(terrain)) {
    drawBiomeSymbol(shape, terrain, x, y, cell);
  }
  shape.rect(x, y, cell, cell).stroke({ color: DARK_OUTLINE, width: 1 });
}

function drawObjects(
  shape: Graphics,
  tile: Visual,
  x: number,
  y: number,
  cell: number,
  texturedBiomes?: ReadonlySet<string>,
) {
  if (!tile.terrain) return;
  const strokeWidth = Math.max(1.5, Math.min(2, cell * 0.04));
  if (tile.resource) {
    const outline = markerOutlineColor(tile.terrain, texturedBiomes);
    shape.circle(x+cell*.78,y+cell*.22,cell*.08).fill(0xd4b080).stroke({color:outline,width:strokeWidth});
  }
  if (tile.city) {
    const outline = markerOutlineColor(tile.terrain, texturedBiomes);
    shape.rect(x+cell*.25,y+cell*.3,cell*.5,cell*.45).fill(0xd4b080).stroke({color:outline,width:2});
  }
  if (tile.outpost) {
    const outline = markerOutlineColor(tile.terrain, texturedBiomes);
    const flagStroke = contrastRatio(DARK_OUTLINE, terrainBackgroundTone(tile.terrain, texturedBiomes)) >= 3 ? DARK_OUTLINE : 0xc6e6f3;
    shape.rect(x+cell*.3,y+cell*.45,cell*.4,cell*.3).fill(0x9cb8cc).stroke({color:outline,width:strokeWidth})
      .moveTo(x+cell*.5,y+cell*.45).lineTo(x+cell*.5,y+cell*.16).lineTo(x+cell*.75,y+cell*.25)
      .lineTo(x+cell*.5,y+cell*.34).stroke({color:flagStroke,width:2});
  }
  if (tile.camp) {
    const fill = tile.camp === 'ruins' ? 0x647a88 : 0xc66e3d;
    const outline = markerOutlineColor(tile.terrain, texturedBiomes);
    shape.poly([x+cell*.5,y+cell*.15,x+cell*.85,y+cell*.5,x+cell*.5,y+cell*.85,x+cell*.15,y+cell*.5])
      .fill(fill).stroke({color:outline,width:2});
  }
}

export function createMapLayers(app: Application, Shape: typeof Graphics, baker?: TerrainBaker) {
  // Stage owns all four graphics and their contexts for the lifetime of this application.
  const terrain = app.stage.addChild(new Shape());
  const objects = app.stage.addChild(new Shape());
  const fog = app.stage.addChild(new Shape());
  const selection = app.stage.addChild(new Shape());
  let previous: WorldMap['tiles'] | undefined;
  let view: Viewport;
  let tiles = new Map<string, Visual>();
  let selected = '';
  let lastTerrainKey = '';
  let lastArtKey = '';
  let lastResolution = 0;

  const getKnownTerrain = (x: number, y: number) => tiles.get(tileKey({ x, y }))?.terrain;

  return (data: WorldMap, key: string, forceTerrain = false) => {
    let moved = false;
    let objectsChanged = false;
    let fogChanged = false;
    const tilesChanged = previous !== data.tiles;
    if (tilesChanged) {
      const next = extent(data.tiles);
      moved = !previous || next.x !== view.x || next.y !== view.y || next.size !== view.size;
      view = next;
      const incoming = new Map<string, Visual>();
      for (const source of data.tiles) {
        const id = tileKey(source);
        const tile = visual(source);
        incoming.set(id, tile);
        const old = tiles.get(id);
        const hasMarker = (v: Visual) => v.resource || v.city || v.outpost || !!v.camp;
        if (!old || old.resource !== tile.resource || old.city !== tile.city ||
            old.outpost !== tile.outpost || old.camp !== tile.camp ||
            (old.terrain !== tile.terrain && (hasMarker(old) || hasMarker(tile)))) objectsChanged = true;
        if (!old || old.fog !== tile.fog) fogChanged = true;
      }
      tiles = incoming;
      previous = data.tiles;
    }

    const artKey = baker?.artKey ?? 'none';
    const artChanged = artKey !== lastArtKey;
    if (artChanged) {
      lastArtKey = artKey;
      objectsChanged = true;
    }
    const resolution = baker?.resolution ?? 1;
    const resolutionChanged = resolution !== lastResolution;
    lastResolution = resolution;
    // The key depends only on tiles, art and resolution; selection changes skip it.
    let groundChanged = forceTerrain;
    if (forceTerrain || tilesChanged || artChanged || resolutionChanged) {
      const nextTerrainKey = terrainRebuildKey(view, getKnownTerrain, artKey, resolution);
      groundChanged = forceTerrain || nextTerrainKey !== lastTerrainKey;
      lastTerrainKey = nextTerrainKey;
    }

    const cell = MAP_PIXELS / view.size;
    if (moved || groundChanged || objectsChanged || fogChanged) {
      if (groundChanged) {
        if (baker?.active) baker.bake(view, getKnownTerrain);
        terrain.clear();
      }
      if (moved || objectsChanged) objects.clear();
      if (moved || fogChanged) fog.clear();
      const baked = !!baker?.active;
      const textured = baker?.texturedBiomes;
      for (const tile of tiles.values()) {
        const x = (tile.x - view.x) * cell;
        const y = (tile.y - view.y) * cell;
        if (groundChanged) drawTerrain(terrain, tile, x, y, cell, textured, baked);
        if (moved || objectsChanged) drawObjects(objects, tile, x, y, cell, textured);
        if ((moved || fogChanged) && tile.fog) fog.rect(x,y,cell,cell).fill({color:0x10171e,alpha:.5});
      }
    }

    if (moved || selected !== key) {
      selected = key;
      selection.clear();
      const tile = tiles.get(key);
      if (tile) {
        const sx = (tile.x - view.x) * cell + 2;
        const sy = (tile.y - view.y) * cell + 2;
        selection
          .rect(sx, sy, cell - 4, cell - 4).stroke({ color: DARK_OUTLINE, width: 5 })
          .rect(sx, sy, cell - 4, cell - 4).stroke({ color: 0xffd19a, width: 3 });
      }
    } else if (!groundChanged && !objectsChanged && !fogChanged) return;
    app.render();
  };
}
