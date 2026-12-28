export type Point = { x: number; y: number };
export type Viewport = Point & { size: number };
type Bounds = Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>;

export const tileKey = ({ x, y }: Point) => `${x},${y}`;

export function clampViewport(world: number, size: number, left: number, top: number): Viewport {
  const clamp = (n: number) => Math.max(0, Math.min(world - size, Math.floor(n)));
  return { x: clamp(left), y: clamp(top), size };
}

export function centered(world: number, size: number, point: Point) {
  return clampViewport(world, size, point.x - Math.floor(size / 2), point.y - Math.floor(size / 2));
}

export function resizeView(world: number, view: Viewport, size: number) {
  return centered(world, size, { x: view.x + view.size / 2, y: view.y + view.size / 2 });
}

export function extent(tiles: Point[]): Viewport {
  const xs = tiles.map(t => t.x);
  const x = Math.min(...xs);
  return { x, y: Math.min(...tiles.map(t => t.y)), size: Math.max(...xs) - x + 1 };
}

export function screenTile(view: Viewport, bounds: Bounds, point: Point) {
  const x = (point.x - bounds.left) / bounds.width;
  const y = (point.y - bounds.top) / bounds.height;
  if (!(x >= 0 && y >= 0 && x < 1 && y < 1)) return;
  return { x: view.x + Math.floor(x * view.size), y: view.y + Math.floor(y * view.size) };
}

export function dragOffset(size: number, bounds: Bounds, from: Point, to: Point) {
  return { x: Math.round((from.x - to.x) * size / bounds.width),
    y: Math.round((from.y - to.y) * size / bounds.height) };
}
