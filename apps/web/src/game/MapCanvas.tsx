import { useEffect, useRef, useState } from 'react';
import type { Application } from 'pixi.js';
import type { WorldMap } from '../api/client';

const colors: Record<string, number> = { frozen_plains: 0x516977, iron_mountains: 0x303e48, dead_cities: 0x665d53,
  black_forest: 0x253e3b, frozen_lakes: 0x427b91, thermal_valleys: 0x7b5b40 };

export function MapCanvas({ data, selected, onSelect, onPan, label, fallback }: { data: WorldMap; selected: string;
  onSelect: (key: string) => void; onPan: (dx: number, dy: number) => void; label: string; fallback: string }) {
  const host = useRef<HTMLDivElement>(null);
  const app = useRef<Application | null>(null);
  const choose = useRef(onSelect);
  choose.current = onSelect;
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const dragged = useRef(false);
  useEffect(() => {
    let disposed = false;
    let initialized: Application | null = null;
    void (async () => {
      try {
        // Static shader/uniform implementations preserve our no-eval CSP.
        await import('pixi.js/unsafe-eval');
        const { Application } = await import('pixi.js');
        const renderer = new Application();
        await renderer.init({ width: 768, height: 768, preference: 'webgl', background: '#10171e',
          autoStart: false, antialias: true, resolution: Math.min(window.devicePixelRatio || 1, 2), autoDensity: true });
        initialized = renderer;
        if (disposed) { renderer.destroy({ removeView: true, releaseGlobalResources: true }, { children: true }); return; }
        renderer.canvas.setAttribute('aria-hidden', 'true');
        host.current!.appendChild(renderer.canvas);
        app.current = renderer;
        setReady(true);
      } catch { if (!disposed) setFailed(true); }
    })();
    return () => {
      disposed = true;
      app.current = null;
      initialized?.destroy({ removeView: true, releaseGlobalResources: true }, { children: true });
    };
  }, []);
  useEffect(() => {
    if (!ready || !app.current) return;
    let cancelled = false;
    void import('pixi.js').then(({ Graphics }) => {
      const renderer = app.current;
      if (cancelled || !renderer) return;
      renderer.stage.removeChildren().forEach(child => child.destroy());
      const left = Math.min(...data.tiles.map(t => t.x)), top = Math.min(...data.tiles.map(t => t.y));
      const width = Math.max(...data.tiles.map(t => t.x)) - left + 1, cell = 768 / width;
      for (const tile of data.tiles) {
        const x = (tile.x - left) * cell, y = (tile.y - top) * cell;
        const shape = new Graphics().rect(x, y, cell, cell).fill(tile.intel ? colors[tile.intel.terrain] : 0x111b23)
          .stroke({ color: 0x10171e, width: 1 });
        if (tile.intel) {
          if (tile.intel.terrain === 'iron_mountains') shape.poly([x+cell*.15,y+cell*.8,x+cell*.5,y+cell*.2,x+cell*.85,y+cell*.8]).fill(0x8c9da6);
          if (tile.intel.terrain === 'black_forest') shape.poly([x+cell*.3,y+cell*.8,x+cell*.5,y+cell*.15,x+cell*.7,y+cell*.8]).fill(0x729a8d);
          if (tile.intel.terrain === 'frozen_lakes') shape.moveTo(x+cell*.15,y+cell*.35).lineTo(x+cell*.6,y+cell*.6).lineTo(x+cell*.8,y+cell*.25).stroke({color:0xb1d6e0,width:2});
          if (tile.intel.terrain === 'dead_cities') shape.rect(x+cell*.25,y+cell*.25,cell*.2,cell*.5).rect(x+cell*.55,y+cell*.4,cell*.2,cell*.35).fill(0x9b8a73);
          if (tile.intel.terrain === 'thermal_valleys') shape.circle(x+cell/2,y+cell/2,cell*.22).fill({color:0xe29b54,alpha:.7});
          if (tile.intel.resource) shape.circle(x+cell*.78,y+cell*.22,cell*.08).fill(0xd4b080);
          if (tile.intel.city) shape.rect(x+cell*.25,y+cell*.3,cell*.5,cell*.45).fill(0xd4b080).stroke({color:0x10171e,width:2});
          if (tile.intel.outpost) shape.rect(x+cell*.3,y+cell*.45,cell*.4,cell*.3).fill(0x9cb8cc)
            .moveTo(x+cell*.5,y+cell*.45).lineTo(x+cell*.5,y+cell*.16).lineTo(x+cell*.75,y+cell*.25)
            .lineTo(x+cell*.5,y+cell*.34).stroke({color:0xc6e6f3,width:2});
          if (tile.intel.camp) shape.poly([x+cell*.5,y+cell*.15,x+cell*.85,y+cell*.5,x+cell*.5,y+cell*.85,x+cell*.15,y+cell*.5])
            .fill(tile.intel.camp.phase === 'ruins' ? 0x647a88 : 0xc66e3d).stroke({color:0x10171e,width:2});
          if (tile.visibility === 'explored') shape.rect(x,y,cell,cell).fill({color:0x10171e,alpha:.5});
        }
        if (`${tile.x},${tile.y}` === selected) shape.rect(x+2,y+2,cell-4,cell-4).stroke({color:0xffd19a,width:3});
        shape.eventMode = 'static';
        shape.cursor = 'pointer';
        shape.on('pointertap', () => { if (!dragged.current) choose.current(`${tile.x},${tile.y}`); });
        renderer.stage.addChild(shape);
      }
      renderer.render();
    });
    return () => { cancelled = true; };
  }, [data, selected, ready]);
  return <div className="map-canvas" ref={host} aria-label={label} role="img"
    onPointerDown={event => { drag.current = { x: event.clientX, y: event.clientY }; dragged.current = false; }}
    onPointerMove={event => { if (drag.current && Math.hypot(event.clientX - drag.current.x, event.clientY - drag.current.y) > 12) dragged.current = true; }}
    onPointerCancel={() => { drag.current = null; }}
    onPointerLeave={() => { drag.current = null; }}
    onPointerUp={event => {
      if (drag.current && dragged.current) {
        const size = Math.sqrt(data.tiles.length), cell = event.currentTarget.clientWidth / size;
        onPan(Math.round((drag.current.x - event.clientX) / cell), Math.round((drag.current.y - event.clientY) / cell));
      }
      drag.current = null;
    }}>{failed && <p className="notice">{fallback}</p>}</div>;
}
