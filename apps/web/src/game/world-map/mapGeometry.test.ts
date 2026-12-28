import { describe, expect, it } from 'vitest';
import { centered, clampViewport, dragOffset, extent, resizeView, screenTile } from './mapGeometry';

describe.each([8, 16, 32])('viewport %i', size => {
  it('clamps home, raid and outpost centering and pan at every corner', () => {
    for (const x of [0,255]) for (const y of [0,255]) {
      const expected = {x:x ? 256-size : 0, y:y ? 256-size : 0, size};
      expect(centered(256,size,{x,y})).toEqual(expected);
      expect(clampViewport(256,size,x ? 300 : -10,y ? 300 : -10)).toEqual(expected);
    }
    expect(centered(128,size,{x:127,y:56})).toEqual({x:128-size,y:56-size/2,size});
  });

  it('round-trips every tile after resize, including fractional CSS dimensions', () => {
    const view = centered(256,size,{x:255,y:255});
    for (const width of [768,319.5]) {
      const bounds = {left:15,top:25,width,height:width-4};
      for (let i=0;i<size;i++) for (let j=0;j<size;j++) {
        const point = {x:15+(i+.5)*width/size,y:25+(j+.5)*bounds.height/size};
        expect(screenTile(view,bounds,point)).toEqual({x:view.x+i,y:view.y+j});
      }
      expect(screenTile(view,bounds,{x:15+width,y:25})).toBeUndefined();
      expect(screenTile(view,bounds,{x:15,y:25+bounds.height})).toBeUndefined();
      expect(dragOffset(size,bounds,{x:width/2,y:0},{x:0,y:bounds.height/2})).toEqual({x:size/2,y:-size/2});
    }
  });
});

it('centers zoom both ways without relying on tile ordering', () => {
  let view = extent([{x:131,y:131},{x:124,y:124}]);
  for (const size of [16,32,16,8]) {
    view = resizeView(256,view,size);
    expect(view).toEqual({size,x:128-size/2,y:128-size/2});
  }
});
