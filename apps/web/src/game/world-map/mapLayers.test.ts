import { afterEach, expect, it, vi } from 'vitest';
import type { Application, Graphics } from 'pixi.js';
import type { WorldMap } from '../../api/client';
import { mountMap } from '../MapCanvas';
import { createMapLayers } from './mapLayers';

class Shape {
  clear = vi.fn().mockReturnThis();
  rect = vi.fn().mockReturnThis();
  fill = vi.fn().mockReturnThis();
  stroke = vi.fn().mockReturnThis();
  circle = vi.fn().mockReturnThis();
  poly = vi.fn().mockReturnThis();
}

function scene() {
  const layers: Shape[] = [];
  const app = {
    stage: {addChild: (shape: Shape) => { layers.push(shape); return shape; }, destroy: vi.fn()},
    render: vi.fn(), renderer: {}, init: vi.fn(), destroy: vi.fn(), canvas: {setAttribute: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn()},
  };
  return {app, layers};
}

function setup() {
  const {app, layers} = scene();
  const draw = createMapLayers(app as unknown as Application, Shape as unknown as typeof Graphics);
  return {draw, layers, app, clears: () => layers.map(s => s.clear.mock.calls.length)};
}

function map(size = 8, left = 0): WorldMap {
  return {tiles: Array.from({length:size*size}, (_,i) => ({
    x:left+i%size, y:Math.floor(i/size), observed_us:1, visibility:'visible',
    intel:{terrain:'frozen_plains',resource:null,city:null,camp:null,outpost:null},
  }))} as WorldMap;
}

it('retains the five layer instances and only redraws the selection', () => {
  const {draw,layers,clears,app} = setup();
  const original = [...layers];
  const data = map(32);
  draw(data,'0,0');
  draw(data,'31,31');
  expect(clears()).toEqual([1,1,1,1,2]);
  expect(layers).toHaveLength(5);
  original.forEach((shape,i) => expect(layers[i]).toBe(shape));
  const refresh = map(32);
  refresh.tiles[0].observed_us = 22;
  refresh.tiles.reverse();
  draw(refresh,'31,31');
  expect(clears()).toEqual([1,1,1,1,2]);
  expect(app.render).toHaveBeenCalledTimes(2);
});

it('separates terrain, historical markers and fog, ignoring even malformed unknown intel', () => {
  const {draw,layers,clears} = setup();
  const data = map();
  const tile = data.tiles[0];
  draw(data,'');
  const refresh = () => draw({...data,tiles:[...data.tiles]},'');
  tile.intel!.terrain = 'black_forest';
  refresh();
  expect(clears()).toEqual([2,1,1,1,1]);
  tile.intel!.resource = 'coal';
  refresh();
  expect(clears()).toEqual([2,2,1,1,1]);
  tile.visibility = 'explored';
  refresh();
  expect(clears()).toEqual([2,3,2,2,1]);
  expect(layers[2].rect).toHaveBeenCalledWith(0,0,96,96);
  tile.visibility = 'unknown';
  refresh();
  expect(clears()).toEqual([3,3,3,3,1]);
  expect(layers[1].circle).toHaveBeenCalledTimes(1);
  expect(layers[0].fill).toHaveBeenCalledWith(0x111b23);
  tile.intel!.terrain = 'iron_mountains';
  refresh();
  expect(clears()).toEqual([3,3,3,3,1]);
});

it.each([8,16,32])('reprojects viewport and selection at size %i', size => {
  const {draw,layers,clears} = setup();
  draw(map(),'2,1');
  draw(map(size,1),'2,1');
  const cell = 768/size;
  expect(clears()).toEqual([2,2,2,2,2]);
  expect(layers[4].rect).toHaveBeenLastCalledWith(cell+2,cell+2,cell-4,cell-4);
  draw(map(size,20),'2,1');
  expect(layers[4].rect).toHaveBeenCalledTimes(4);
  expect(clears()).toEqual([3,3,3,3,3]);
});

const mock = vi.hoisted(() => ({next: vi.fn()}));
vi.mock('pixi.js/unsafe-eval', () => ({}));
vi.mock('pixi.js', () => ({Application: class { constructor() { return mock.next(); } }, Graphics: Shape}));
afterEach(() => vi.unstubAllGlobals());

function mount() {
  vi.stubGlobal('window',{devicePixelRatio:1});
  const host = {appendChild:vi.fn()};
  const ready = vi.fn(), failed = vi.fn();
  const {app,layers} = scene();
  mock.next.mockReturnValue(app);
  const dispose = mountMap(host as unknown as HTMLDivElement,ready,failed);
  return {app,layers,ready,failed,dispose,host};
}

it('destroys the scoped application once and starts a fresh stage on remount', async () => {
  const first = mount();
  await vi.waitFor(() => expect(first.ready).toHaveBeenCalled());
  expect(first.app.init).toHaveBeenCalledWith(expect.objectContaining({autoStart:false}));
  first.dispose();
  first.dispose();
  expect(first.app.destroy).toHaveBeenCalledTimes(1);
  expect(first.app.destroy).toHaveBeenCalledWith({removeView:true},{children:true,context:true});
  const second = mount();
  await vi.waitFor(() => expect(second.ready).toHaveBeenCalled());
  expect(second.layers).toHaveLength(5);
  second.layers.forEach(layer => expect(first.layers).not.toContain(layer));
  second.dispose();
});

it('disposes late initialization without attaching the canvas', async () => {
  const m = mount();
  let resolve!: () => void;
  m.app.init.mockReturnValue(new Promise<void>(done => {resolve=done;}));
  await vi.waitFor(() => expect(m.app.init).toHaveBeenCalled());
  m.dispose();
  resolve();
  await vi.waitFor(() => expect(m.app.destroy).toHaveBeenCalledTimes(1));
  expect(m.host.appendChild).not.toHaveBeenCalled();
  expect(m.ready).not.toHaveBeenCalled();
});

it('requests HTML fallback and frees the stage when WebGL init fails', async () => {
  const m = mount();
  m.app.renderer = null!;
  m.app.init.mockRejectedValue(new Error('WebGL unavailable'));
  await vi.waitFor(() => expect(m.failed).toHaveBeenCalled());
  m.dispose();
  expect(m.app.stage.destroy).toHaveBeenCalledTimes(1);
  expect(m.host.appendChild).not.toHaveBeenCalled();
});

it('bakes terrain only on terrain-visual changes, not on selection, fog or unchanged refresh', () => {
  const {app} = scene();
  const baker = {
    artKey: 'frozen_plains,iron_mountains+masks',
    active: true,
    texturedBiomes: new Set(['frozen_plains', 'iron_mountains']),
    resolution: 1,
    bake: vi.fn(),
    invalidate: vi.fn(),
    dispose: vi.fn(),
  };
  const draw = createMapLayers(app as unknown as Application, Shape as unknown as typeof Graphics, baker);
  const data = map(8);
  draw(data, '0,0');
  expect(baker.bake).toHaveBeenCalledTimes(1);
  // Selection change does not rebake
  draw(data, '3,4');
  expect(baker.bake).toHaveBeenCalledTimes(1);
  // 15s refresh with new array, changed observed_us and reversed order does not rebake
  const refresh = map(8);
  refresh.tiles[0].observed_us = 999;
  refresh.tiles.reverse();
  draw(refresh, '3,4');
  expect(baker.bake).toHaveBeenCalledTimes(1);
  // Fog-only change (visible -> explored) does not rebake terrain
  refresh.tiles[0].visibility = 'explored';
  draw({...refresh, tiles: [...refresh.tiles]}, '3,4');
  expect(baker.bake).toHaveBeenCalledTimes(1);
  // Biome change DOES rebake terrain
  refresh.tiles[0].intel!.terrain = 'iron_mountains';
  draw({...refresh, tiles: [...refresh.tiles]}, '3,4');
  expect(baker.bake).toHaveBeenCalledTimes(2);
  // Force rebake (e.g. after WebGL context restore) DOES rebake
  draw(refresh, '3,4', true);
  expect(baker.bake).toHaveBeenCalledTimes(3);
});
