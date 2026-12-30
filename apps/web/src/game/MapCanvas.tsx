import { dragOffset, extent, screenTile, tileKey } from './world-map/mapGeometry';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createMapLayers, MAP_PIXELS } from './world-map/mapLayers';
import { createTerrainBaker, type TerrainBaker } from './world-map/terrainBaker';
import type { Application } from 'pixi.js';
import type { WorldMap } from '../api/client';

export function mountMap(host: HTMLDivElement,
  onReady: (app: Application, draw: ReturnType<typeof createMapLayers>, onRedraw: (fn: (forceTerrain?: boolean) => void) => void) => void,
  onFailure: () => void) {
  let disposed = false;
  let initialized: Application | null = null;
  let baker: TerrainBaker | null = null;
  let canvas: HTMLCanvasElement | null = null;
  let redraw: ((forceTerrain?: boolean) => void) | null = null;
  const onContextLost = (event: Event) => {
    event.preventDefault();
    baker?.invalidate();
  };
  const onContextRestored = () => {
    if (!disposed) redraw?.(true);
  };
  function release() {
    if (canvas) {
      canvas.removeEventListener('webglcontextlost', onContextLost);
      canvas.removeEventListener('webglcontextrestored', onContextRestored);
      canvas = null;
    }
    baker?.dispose();
    baker = null;
    redraw = null;
    const instance = initialized;
    initialized = null;
    if (!instance) return;
    if (instance.renderer) instance.destroy({ removeView: true }, { children: true, context: true });
    else instance.stage.destroy({children: true});
  }
  void (async () => {
    try {
      // Static shader/uniform implementations preserve our no-eval CSP.
      await import('pixi.js/unsafe-eval');
      const pixi = await import('pixi.js');
      if (disposed) return;
      const renderer = new pixi.Application();
      try {
        await renderer.init({ width: MAP_PIXELS, height: MAP_PIXELS, preference: 'webgl', background: '#10171e',
          autoStart: false, antialias: true, resolution: Math.min(window.devicePixelRatio || 1, 2), autoDensity: true });
      } finally {
        // Unmount during init must defer destruction until the promise settles.
        initialized = renderer;
      }
      if (disposed) { release(); return; }
      renderer.canvas.setAttribute('aria-hidden', 'true');
      canvas = renderer.canvas;
      canvas.addEventListener('webglcontextlost', onContextLost);
      canvas.addEventListener('webglcontextrestored', onContextRestored);
      host.appendChild(renderer.canvas);
      if (renderer.renderer?.name === 'webgl') {
        baker = createTerrainBaker(renderer, pixi, MAP_PIXELS, () => {
          if (!disposed) redraw?.();
        });
      }
      onReady(renderer, createMapLayers(renderer, pixi.Graphics, baker ?? undefined), fn => { redraw = fn; });
    } catch {
      release();
      if (!disposed) onFailure();
    }
  })();
  return () => {
    disposed = true;
    release();
  };
}

export function MapCanvas({ data, selected, onSelect, onPan, label, fallback }: { data: WorldMap; selected: string;
  onSelect?: (key: string) => void; onPan: (dx: number, dy: number) => void; label: string; fallback: string }) {
  const host = useRef<HTMLDivElement>(null);
  const app = useRef<Application | null>(null);
  const update = useRef<ReturnType<typeof createMapLayers> | null>(null);
  const latest = useRef({ data, selected });
  latest.current = { data, selected };
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const drag = useRef<{ x: number; y: number; pointer: number; data: WorldMap } | null>(null);
  const dragged = useRef(false);
  useEffect(() => {
    const dispose = mountMap(host.current!, (renderer, draw, setRedraw) => {
      update.current = draw;
      app.current = renderer;
      setRedraw(forceTerrain => {
        update.current?.(latest.current.data, latest.current.selected, forceTerrain);
      });
      setReady(true);
    }, () => setFailed(true));
    return () => {
      update.current = null;
      app.current = null;
      drag.current = null;
      dispose();
    };
  }, []);
  useLayoutEffect(() => {
    if (ready) update.current?.(data, selected);
  }, [data, selected, ready]);
  return <div className="map-canvas" ref={host} aria-label={label} role="img"
    style={{cursor: ready && onSelect ? 'pointer' : undefined}}
    onPointerDown={event => {
      if (!ready || !onSelect || !event.isPrimary || event.button !== 0) return;
      drag.current = { x: event.clientX, y: event.clientY, pointer: event.pointerId, data };
      dragged.current = false;
    }}
    onPointerMove={event => {
      const start = drag.current;
      if (start?.pointer === event.pointerId && Math.hypot(event.clientX-start.x,event.clientY-start.y) > 12)
        dragged.current = true;
    }}
    onPointerCancel={() => { drag.current = null; }}
    onPointerLeave={() => { drag.current = null; }}
    onPointerUp={event => {
      const start = drag.current;
      if (!start || start.pointer !== event.pointerId) return;
      drag.current = null;
      const bounds = app.current?.canvas.getBoundingClientRect();
      if (!bounds?.width || !bounds.height || !onSelect || start.data !== data) return;
      const view = extent(data.tiles);
      const end = { x: event.clientX, y: event.clientY };
      if (dragged.current || Math.hypot(end.x-start.x,end.y-start.y) > 12) {
        const offset = dragOffset(view.size,bounds,start,end);
        onPan(offset.x,offset.y);
      } else {
        const tile = screenTile(view,bounds,end);
        if (tile) onSelect(tileKey(tile));
      }
    }}>{failed && <p className="notice">{fallback}</p>}</div>;
}
