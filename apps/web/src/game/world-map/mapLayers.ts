import type { Application, Graphics } from 'pixi.js';
import type { WorldMap } from '../../api/client';
import { extent, tileKey, type Viewport } from './mapGeometry';

export const MAP_PIXELS = 768;

const colors: Record<string, number> = { frozen_plains: 0x516977, iron_mountains: 0x303e48, dead_cities: 0x665d53,
  black_forest: 0x253e3b, frozen_lakes: 0x427b91, thermal_valleys: 0x7b5b40 };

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

function drawTerrain(shape: Graphics, {terrain}: Visual, x: number, y: number, cell: number) {
  shape.rect(x, y, cell, cell).fill(terrain ? colors[terrain] : 0x111b23)
    .stroke({ color: 0x10171e, width: 1 });
  if (terrain) {
    if (terrain === 'iron_mountains') shape.poly([x+cell*.15,y+cell*.8,x+cell*.5,y+cell*.2,x+cell*.85,y+cell*.8]).fill(0x8c9da6);
    if (terrain === 'black_forest') shape.poly([x+cell*.3,y+cell*.8,x+cell*.5,y+cell*.15,x+cell*.7,y+cell*.8]).fill(0x729a8d);
    if (terrain === 'frozen_lakes') shape.moveTo(x+cell*.15,y+cell*.35).lineTo(x+cell*.6,y+cell*.6).lineTo(x+cell*.8,y+cell*.25).stroke({color:0xb1d6e0,width:2});
    if (terrain === 'dead_cities') shape.rect(x+cell*.25,y+cell*.25,cell*.2,cell*.5).rect(x+cell*.55,y+cell*.4,cell*.2,cell*.35).fill(0x9b8a73);
    if (terrain === 'thermal_valleys') shape.circle(x+cell/2,y+cell/2,cell*.22).fill({color:0xe29b54,alpha:.7});
  }
}

function drawObjects(shape: Graphics, tile: Visual, x: number, y: number, cell: number) {
  if (tile.resource) shape.circle(x+cell*.78,y+cell*.22,cell*.08).fill(0xd4b080);
  if (tile.city) shape.rect(x+cell*.25,y+cell*.3,cell*.5,cell*.45).fill(0xd4b080).stroke({color:0x10171e,width:2});
  if (tile.outpost) shape.rect(x+cell*.3,y+cell*.45,cell*.4,cell*.3).fill(0x9cb8cc)
    .moveTo(x+cell*.5,y+cell*.45).lineTo(x+cell*.5,y+cell*.16).lineTo(x+cell*.75,y+cell*.25)
    .lineTo(x+cell*.5,y+cell*.34).stroke({color:0xc6e6f3,width:2});
  if (tile.camp) shape.poly([x+cell*.5,y+cell*.15,x+cell*.85,y+cell*.5,x+cell*.5,y+cell*.85,x+cell*.15,y+cell*.5])
    .fill(tile.camp === 'ruins' ? 0x647a88 : 0xc66e3d).stroke({color:0x10171e,width:2});
}

export function createMapLayers(app: Application, Shape: typeof Graphics) {
  // Stage owns all four graphics and their contexts for the lifetime of this application.
  const terrain = app.stage.addChild(new Shape());
  const objects = app.stage.addChild(new Shape());
  const fog = app.stage.addChild(new Shape());
  const selection = app.stage.addChild(new Shape());
  let previous: WorldMap['tiles'] | undefined;
  let view: Viewport;
  let tiles = new Map<string, Visual>();
  let selected = '';

  return (data: WorldMap, key: string) => {
    let moved = false;
    let groundChanged = false;
    let objectsChanged = false;
    let fogChanged = false;
    if (previous !== data.tiles) {
      const next = extent(data.tiles);
      moved = !previous || next.x !== view.x || next.y !== view.y || next.size !== view.size;
      view = next;
      const incoming = new Map<string, Visual>();
      for (const source of data.tiles) {
        const id = tileKey(source);
        const tile = visual(source);
        incoming.set(id, tile);
        const old = tiles.get(id);
        if (!old || old.terrain !== tile.terrain) groundChanged = true;
        if (!old || old.resource !== tile.resource || old.city !== tile.city ||
            old.outpost !== tile.outpost || old.camp !== tile.camp) objectsChanged = true;
        if (!old || old.fog !== tile.fog) fogChanged = true;
      }
      tiles = incoming;
      previous = data.tiles;
    }

    const cell = MAP_PIXELS / view.size;
    if (moved || groundChanged || objectsChanged || fogChanged) {
      if (moved || groundChanged) terrain.clear();
      if (moved || objectsChanged) objects.clear();
      if (moved || fogChanged) fog.clear();
      for (const tile of tiles.values()) {
        const x = (tile.x - view.x) * cell;
        const y = (tile.y - view.y) * cell;
        if (moved || groundChanged) drawTerrain(terrain, tile, x, y, cell);
        if (moved || objectsChanged) drawObjects(objects, tile, x, y, cell);
        if ((moved || fogChanged) && tile.fog) fog.rect(x,y,cell,cell).fill({color:0x10171e,alpha:.5});
      }
    }

    if (moved || selected !== key) {
      selected = key;
      selection.clear();
      const tile = tiles.get(key);
      if (tile) selection.rect((tile.x-view.x)*cell+2,(tile.y-view.y)*cell+2,cell-4,cell-4)
        .stroke({color:0xffd19a,width:3});
    } else if (!groundChanged && !objectsChanged && !fogChanged) return;
    app.render();
  };
}
