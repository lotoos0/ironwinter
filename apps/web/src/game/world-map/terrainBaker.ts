import type {
  Application,
  Container,
  Graphics,
  ImageSource,
  Rectangle,
  RenderTexture,
  Sprite,
  Texture,
  TilingSprite,
} from 'pixi.js';
import type { Viewport } from './mapGeometry';
import {
  BIOME_PRIORITY,
  FLAT_BIOME_COLORS,
  MASK_CONTENT,
  MASK_PAD,
  MASK_PITCH,
  cornerMaskIndex,
  resolveTerrainUrls,
  textureTransform,
} from './terrainLogic';

const terrainGlob = import.meta.glob<string>('./terrain/*.webp', {
  eager: true,
  query: '?url',
  import: 'default',
});

export interface PixiTerrainKit {
  Container: typeof Container;
  Graphics: typeof Graphics;
  ImageSource: typeof ImageSource;
  Rectangle: typeof Rectangle;
  RenderTexture: typeof RenderTexture;
  Sprite: typeof Sprite;
  Texture: typeof Texture;
  TilingSprite: typeof TilingSprite;
}

export interface TerrainBaker {
  readonly artKey: string;
  readonly active: boolean;
  readonly texturedBiomes: ReadonlySet<string>;
  readonly resolution: number;
  bake(view: Viewport, getKnownTerrain: (x: number, y: number) => string | undefined): void;
  invalidate(): void;
  dispose(): void;
}

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => {
      if (typeof img.decode === 'function') {
        img.decode().then(() => resolve(img), () => resolve(img));
      } else {
        resolve(img);
      }
    };
    img.onerror = () => reject(new Error('Failed to load terrain image'));
    img.src = url;
  });
}

// Invert alpha once on CPU so Pixi's built-in 'erase' blend mode (dst * (1 - srcAlpha))
// cuts the exact coverage stored in the mask sheet's alpha channel, including the 4 px extrusion.
function invertMaskAlpha(img: HTMLImageElement): HTMLCanvasElement {
  const canvas = document.createElement('canvas');
  canvas.width = img.naturalWidth || 512;
  canvas.height = img.naturalHeight || 512;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('2D context unavailable for mask inversion');
  ctx.drawImage(img, 0, 0);
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const px = data.data;
  for (let i = 0; i < px.length; i += 4) {
    px[i] = 255;
    px[i + 1] = 255;
    px[i + 2] = 255;
    px[i + 3] = 255 - px[i + 3];
  }
  ctx.putImageData(data, 0, 0);
  return canvas;
}

export function createTerrainBaker(
  app: Application,
  pixi: PixiTerrainKit,
  mapPixels: number,
  onReady: () => void,
  globOverride?: Record<string, string>,
): TerrainBaker {
  const urls = resolveTerrainUrls(globOverride ?? terrainGlob);
  const biomeTextures = new Map<string, Texture>();
  const texturedBiomes = new Set<string>();
  let maskSource: ImageSource | null = null;
  let maskFrames: Texture[] | null = null;
  let disposed = false;

  const resolution = app.renderer.resolution || 1;
  // The two full-size render targets exist only after a biome texture has loaded,
  // so a client without terrain art keeps the UI-04C allocations.
  let targets: { baked: RenderTexture; scratch: RenderTexture; bakedSprite: Sprite; scratchSprite: Sprite } | null = null;

  function ensureTargets() {
    if (targets) return targets;
    const baked = pixi.RenderTexture.create({ width: mapPixels, height: mapPixels, resolution });
    const scratch = pixi.RenderTexture.create({ width: mapPixels, height: mapPixels, resolution });
    const bakedSprite = new pixi.Sprite(baked);
    bakedSprite.visible = false;
    app.stage.addChildAt(bakedSprite, 0);
    targets = { baked, scratch, bakedSprite, scratchSprite: new pixi.Sprite(scratch) };
    return targets;
  }

  const flatFill = new pixi.Graphics();
  // Square cut-outs for packs without the mask sheet use sprites: PixiJS does not
  // apply a Graphics blendMode unless the Graphics is inside a render group.
  const squarePool: Sprite[] = [];
  const maskLayer = new pixi.Container();
  const tiling = new pixi.TilingSprite({ texture: pixi.Texture.EMPTY, width: mapPixels, height: mapPixels });
  const spritePool: Sprite[] = [];

  let artKey = 'none';
  function updateArtKey() {
    const names = [...texturedBiomes].sort().join(',');
    artKey = names || maskFrames ? names + (maskFrames ? '+masks' : '') : 'none';
  }

  // A mask sheet without any biome texture keeps the plain UI-04C drawing.
  function hasAnyAsset() {
    return texturedBiomes.size > 0;
  }

  function drawFill(biome: string, target: RenderTexture, view: Viewport, clear: boolean) {
    const tex = biomeTextures.get(biome);
    if (tex) {
      const tf = textureTransform(view, mapPixels);
      tiling.texture = tex;
      tiling.width = mapPixels;
      tiling.height = mapPixels;
      tiling.tileScale.set(tf.scale, tf.scale);
      tiling.tilePosition.set(tf.offsetX, tf.offsetY);
      app.renderer.render({ container: tiling, target, clear });
    } else {
      flatFill.clear();
      flatFill.rect(0, 0, mapPixels, mapPixels).fill(FLAT_BIOME_COLORS[biome] ?? 0x516977);
      app.renderer.render({ container: flatFill, target, clear });
    }
  }

  const tasks: Promise<void>[] = [];
  for (const [biome, url] of Object.entries(urls.biomes)) {
    if (!url) continue;
    tasks.push(
      loadImage(url).then(img => {
        if (disposed) return;
        const source = new pixi.ImageSource({
          resource: img,
          addressMode: 'repeat',
          scaleMode: 'linear',
          autoGenerateMipmaps: true,
        });
        biomeTextures.set(biome, new pixi.Texture({ source }));
        texturedBiomes.add(biome);
        ensureTargets();
      }).catch(() => {
        // Missing or failed biome texture falls back to flat colour and symbol without retrying.
      }),
    );
  }

  if (urls.masks) {
    tasks.push(
      loadImage(urls.masks).then(img => {
        if (disposed) return;
        const canvas = invertMaskAlpha(img);
        const source = new pixi.ImageSource({
          resource: canvas,
          scaleMode: 'linear',
          autoGenerateMipmaps: false,
        });
        maskSource = source;
        maskFrames = Array.from({ length: 16 }, (_, idx) => {
          const fx = idx % 4;
          const fy = Math.floor(idx / 4);
          return new pixi.Texture({
            source,
            frame: new pixi.Rectangle(
              fx * MASK_PITCH + MASK_PAD,
              fy * MASK_PITCH + MASK_PAD,
              MASK_CONTENT,
              MASK_CONTENT,
            ),
          });
        });
      }).catch(() => {
        // Missing or failed mask sheet falls back to unmasked square tiles for loaded textures.
      }),
    );
  }

  if (tasks.length > 0) {
    void Promise.allSettled(tasks).then(() => {
      if (disposed) return;
      updateArtKey();
      if (hasAnyAsset()) onReady();
    });
  }

  return {
    get artKey() { return artKey; },
    get active() { return !disposed && hasAnyAsset(); },
    get texturedBiomes() { return texturedBiomes; },
    get resolution() { return app.renderer.resolution || 1; },
    invalidate() {
      if (disposed || !targets) return;
      targets.bakedSprite.visible = false;
    },
    bake(view, getKnownTerrain) {
      if (disposed || !hasAnyAsset()) {
        if (targets) targets.bakedSprite.visible = false;
        return;
      }
      const { baked, scratch, bakedSprite, scratchSprite } = ensureTargets();

      // 1. Base fill: frozen_plains (lowest biome).
      drawFill('frozen_plains', baked, view, true);

      // Collect higher biomes present among known tiles in this view.
      const present = new Set<string>();
      for (let dy = 0; dy < view.size; dy++) {
        for (let dx = 0; dx < view.size; dx++) {
          const terrain = getKnownTerrain(view.x + dx, view.y + dy);
          if (terrain && terrain !== 'frozen_plains') present.add(terrain);
        }
      }

      const cell = mapPixels / view.size;

      // 2. Higher biomes in priority order.
      for (let i = 1; i < BIOME_PRIORITY.length; i++) {
        const biome = BIOME_PRIORITY[i];
        if (!present.has(biome)) continue;

        drawFill(biome, scratch, view, true);

        if (maskFrames) {
          let used = 0;
          for (let cy = 0; cy <= view.size; cy++) {
            for (let cx = 0; cx <= view.size; cx++) {
              const idx = cornerMaskIndex(biome, cx, cy, view, getKnownTerrain);
              if (idx === 15) continue; // Full coverage: nothing to erase.
              let sp = spritePool[used];
              if (!sp) {
                sp = new pixi.Sprite(maskFrames[idx]);
                sp.blendMode = 'erase';
                spritePool.push(sp);
              } else {
                sp.texture = maskFrames[idx];
              }
              sp.x = cx * cell - cell / 2;
              sp.y = cy * cell - cell / 2;
              sp.width = cell;
              sp.height = cell;
              sp.visible = true;
              if (sp.parent !== maskLayer) maskLayer.addChild(sp);
              used++;
            }
          }
          for (let k = used; k < spritePool.length; k++) spritePool[k].visible = false;
          if (used > 0) {
            app.renderer.render({ container: maskLayer, target: scratch, clear: false });
          }
        } else {
          // Partial pack without mask sheet: erase all non-matching tile squares.
          let used = 0;
          for (let dy = 0; dy < view.size; dy++) {
            for (let dx = 0; dx < view.size; dx++) {
              if (getKnownTerrain(view.x + dx, view.y + dy) === biome) continue;
              let sp = squarePool[used];
              if (!sp) {
                sp = new pixi.Sprite(pixi.Texture.WHITE);
                sp.blendMode = 'erase';
                squarePool.push(sp);
              }
              sp.x = dx * cell;
              sp.y = dy * cell;
              sp.width = cell;
              sp.height = cell;
              sp.visible = true;
              if (sp.parent !== maskLayer) maskLayer.addChild(sp);
              used++;
            }
          }
          for (let k = used; k < squarePool.length; k++) squarePool[k].visible = false;
          if (used > 0) {
            app.renderer.render({ container: maskLayer, target: scratch, clear: false });
          }
        }

        app.renderer.render({ container: scratchSprite, target: baked, clear: false });
      }

      bakedSprite.visible = true;
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      for (const tex of biomeTextures.values()) tex.destroy(true);
      biomeTextures.clear();
      texturedBiomes.clear();
      if (maskFrames) {
        for (const frame of maskFrames) frame.destroy(false);
        maskFrames = null;
      }
      maskSource?.destroy();
      maskSource = null;
      for (const sp of spritePool) sp.destroy();
      spritePool.length = 0;
      for (const sp of squarePool) sp.destroy();
      squarePool.length = 0;
      maskLayer.destroy();
      flatFill.destroy();
      tiling.destroy();
      if (targets) {
        targets.bakedSprite.destroy();
        targets.scratchSprite.destroy();
        targets.baked.destroy(true);
        targets.scratch.destroy(true);
        targets = null;
      }
    },
  };
}
