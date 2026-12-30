import type { Application, Graphics } from 'pixi.js';
import type { WorldMap } from '../../api/client';
import { extent, tileKey, type Viewport } from './mapGeometry';
import type { TerrainBaker } from './terrainBaker';
import {
  DARK_OUTLINE,
  FLAT_BIOME_COLORS,
  FOG_ALPHA,
  FOG_COLOR,
  UNKNOWN_COLOR,
  historicalMarkerOutlineColor,
  contrastRatio,
  markerOutlineColor,
  terrainBackgroundTone,
  terrainRebuildKey,
} from './terrainLogic';

export const MAP_PIXELS = 768;

// Keep only what the renderer can actually show. No live lookup for explored contacts.
function visual(tile: WorldMap['tiles'][number]) {
  const intel = tile.visibility === 'visible' || tile.visibility === 'explored' ? tile.intel : null;
  return {
    x: tile.x, y: tile.y, terrain: intel?.terrain,
    resource: !!intel?.resource, city: !!intel?.city, outpost: !!intel?.outpost,
    camp: intel?.camp ? (intel.camp.phase === 'ruins' ? 'ruins' : 'active') : null,
    fog: !!intel && tile.visibility === 'explored',
    visibility: tile.visibility,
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
  historical = false,
) {
  if (!tile.terrain) return;
  if (tile.visibility !== (historical ? 'explored' : 'visible')) return;
  const strokeWidth = Math.max(1.5, Math.min(2, cell * 0.04));
  if (!tile.resource && !tile.city && !tile.outpost && !tile.camp) return;
  const outline = historical
    ? historicalMarkerOutlineColor(tile.terrain, texturedBiomes)
    : markerOutlineColor(tile.terrain, texturedBiomes);
  const paint = (fill: number, width = 2, historicalFill = false) => {
    if (!historical) shape.fill(fill);
    else if (historicalFill) shape.fill({ color: 0x718797, alpha: 0.65 });
    shape.stroke({ color: outline, width });
  };

  if (tile.resource) {
    shape.circle(x+cell*.78,y+cell*.22,cell*.08);
    paint(0xd4b080, strokeWidth);
  }
  if (tile.city) {
    shape.rect(x+cell*.25,y+cell*.3,cell*.5,cell*.45);
    paint(0xd4b080);
  }
  if (tile.outpost) {
    const flagStroke = historical ? outline
      : contrastRatio(DARK_OUTLINE, terrainBackgroundTone(tile.terrain, texturedBiomes)) >= 3 ? DARK_OUTLINE : 0xc6e6f3;
    shape.rect(x+cell*.3,y+cell*.45,cell*.4,cell*.3);
    paint(0x9cb8cc, strokeWidth);
    shape.moveTo(x+cell*.5,y+cell*.45).lineTo(x+cell*.5,y+cell*.16).lineTo(x+cell*.75,y+cell*.25)
      .lineTo(x+cell*.5,y+cell*.34).stroke({color:flagStroke,width:2});
  }
  if (tile.camp) {
    const fill = tile.camp === 'ruins' ? 0x647a88 : 0xc66e3d;
    const diamond = [x+cell*.5,y+cell*.15,x+cell*.85,y+cell*.5,x+cell*.5,y+cell*.85,x+cell*.15,y+cell*.5];
    // The Canvas fallback renderer does not close stroked polygons.
    if (historical) diamond.push(x+cell*.5,y+cell*.15);
    shape.poly(diamond);
    paint(fill, 2, tile.camp === 'ruins');
    if (historical && tile.camp === 'ruins') {
      shape.moveTo(x+cell*.35,y+cell*.65).lineTo(x+cell*.65,y+cell*.35).stroke({color:outline,width:strokeWidth});
    }
  }
}

export function createMapLayers(app: Application, Shape: typeof Graphics, baker?: TerrainBaker) {
  // Stage owns all five graphics and their contexts for the lifetime of this application.
  const terrain = app.stage.addChild(new Shape());
  const objects = app.stage.addChild(new Shape());
  const fog = app.stage.addChild(new Shape());
  const history = app.stage.addChild(new Shape());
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
    let historyChanged = false;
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
        if (!old) {
          objectsChanged = true;
          historyChanged = true;
        } else if (old.resource !== tile.resource || old.city !== tile.city ||
            old.outpost !== tile.outpost || old.camp !== tile.camp ||
            ((old.terrain !== tile.terrain || old.visibility !== tile.visibility) && (hasMarker(old) || hasMarker(tile)))) {
          if ((hasMarker(old) && old.visibility === 'visible') || (hasMarker(tile) && tile.visibility === 'visible')) objectsChanged = true;
          if ((hasMarker(old) && old.visibility === 'explored') || (hasMarker(tile) && tile.visibility === 'explored')) historyChanged = true;
        }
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
      historyChanged = true;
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
    if (moved || groundChanged || objectsChanged || historyChanged || fogChanged) {
      if (groundChanged) {
        if (baker?.active) baker.bake(view, getKnownTerrain);
        terrain.clear();
      }
      if (moved || objectsChanged) objects.clear();
      if (moved || historyChanged) history.clear();
      if (moved || fogChanged) fog.clear();
      const baked = !!baker?.active;
      const textured = baker?.texturedBiomes;
      for (const tile of tiles.values()) {
        const x = (tile.x - view.x) * cell;
        const y = (tile.y - view.y) * cell;
        if (groundChanged) drawTerrain(terrain, tile, x, y, cell, textured, baked);
        if (moved || objectsChanged) drawObjects(objects, tile, x, y, cell, textured);
        if (moved || historyChanged) drawObjects(history, tile, x, y, cell, textured, true);
        if ((moved || fogChanged) && tile.fog) fog.rect(x,y,cell,cell).fill({color:FOG_COLOR,alpha:FOG_ALPHA});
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
    } else if (!groundChanged && !objectsChanged && !historyChanged && !fogChanged) return;
    app.render();
  };
}
