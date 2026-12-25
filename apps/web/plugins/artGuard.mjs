import {createHash} from 'node:crypto';
import {existsSync, readFileSync} from 'node:fs';
import {relative, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const repoRoot = resolve(fileURLToPath(new URL('.', import.meta.url)), '../../..');
const IMAGE_EXT = /\.(webp|png|svg|gif|jpe?g|avif)$/i;

/** Third-party capability probes embedded in vendor chunks — not game artwork. */
const BENIGN_EMBEDDED_HASHES = new Set([
  '5e3d382db4dd83d59aa5742793ad6b7903409e865c83bcbc54835049f043bc15', // PixiJS 1×1 white PNG
  '04dfc8e1a6e59e36a3a3a5c15443a97a92a6d2a7da9d276b050d58be3c7952a7', // PixiJS AVIF feature detect (detectAvif.mjs)
  '52dc24c0429ea6ccc5b579a6da8bb79bf41e471fe5108a62009f3c2e195551c0', // PixiJS WebP feature detect (detectWebp.mjs)
]);

const RASTER_DATA_URI =
  /data:image\/(?!svg\+xml)([a-z0-9.+-]+)((?:;[^,]+)*);base64,([^"'`\s)]+)/gi;
const SVG_DATA_URI =
  /data:image\/svg\+xml((?:;[^,]+)*),([^"'`\s)]+)/gi;
const RUNTIME_SVG_PAYLOAD = /^\$\{/;

function digest(data) {
  return createHash('sha256').update(data).digest('hex');
}

function relPath(abs) {
  return relative(repoRoot, abs).replaceAll('\\', '/');
}

function filePathFromId(id) {
  return id.split('?')[0];
}

function isProjectOwned(asset) {
  return !asset.status && !asset.sha256;
}

function assertBundledHash(hash, label, assets) {
  if (BENIGN_EMBEDDED_HASHES.has(hash)) return;
  const matches = assets.filter(a => a.sha256 === hash);
  if (!matches.length) {
    throw new Error(`Art guard: unregistered bundled image ${label} (${hash})`);
  }
  if (matches.some(a => a.status === 'internal-review')) {
    throw new Error(`Art guard: bundled image ${label} is still internal-review in the manifest`);
  }
  if (matches.every(a => a.status && a.status !== 'approved')) {
    throw new Error(`Art guard: bundled image ${label} is not approved`);
  }
}

function svgPayloadBytes(payload, label) {
  if (payload.startsWith('<')) return Buffer.from(payload, 'utf8');
  try {
    return Buffer.from(decodeURIComponent(payload));
  } catch {
    throw new Error(`Art guard: malformed percent-encoding in SVG data URI (${label})`);
  }
}

function assertStaticSvgDataUri(params, payload, label, assets) {
  if (RUNTIME_SVG_PAYLOAD.test(payload)) return;
  const bytes = /(?:^|;)base64(?:;|$)/i.test(params)
    ? Buffer.from(payload, 'base64')
    : svgPayloadBytes(payload, label);
  assertBundledHash(digest(bytes), `${label} inline svg`, assets);
}

/** Bundle chunks expose Rollup output in `code`; legacy assets may use `source`. */
function bundleItemText(item) {
  if (typeof item.code === 'string') return item.code;
  if (typeof item.source === 'string') return item.source;
  if (item.source != null) return Buffer.from(item.source).toString('utf8');
  return '';
}

// Static data: image payloads anywhere in bundled JS/CSS text (including quoted css url("data:…")).
// Skips only immediate template placeholders (`${…}` after the comma), as in PixiJS loadSVG helpers.
// Not covered: runtime-built URIs, non-data: URLs, or payloads split across string concatenation.
export function scanBundledSourceForImages(source, label, assets) {
  if (typeof source !== 'string') return;
  for (const match of source.matchAll(RASTER_DATA_URI)) {
    const subtype = match[1].toLowerCase();
    assertBundledHash(digest(Buffer.from(match[3], 'base64')), `${label} data:${subtype}`, assets);
  }
  for (const match of source.matchAll(SVG_DATA_URI)) {
    assertStaticSvgDataUri(match[1], match[2], label, assets);
  }
}

export function artGuardPlugin() {
  let assets = [];
  const manifestByPath = new Map();

  return {
    name: 'ironwinter-art-guard',
    apply: 'build',
    buildStart() {
      const manifest = JSON.parse(readFileSync(resolve(repoRoot, 'assets/manifest.json'), 'utf8'));
      assets = manifest.assets;
      manifestByPath.clear();
      for (const asset of assets) manifestByPath.set(asset.path, asset);
    },
    load(id) {
      const file = filePathFromId(id);
      if (!file.includes('/src/') || !IMAGE_EXT.test(file)) return null;
      if (!existsSync(file)) return null;
      const path = relPath(file);
      const entry = manifestByPath.get(path);
      const hash = digest(readFileSync(file));
      if (!entry) {
        throw new Error(`Art guard: ${path} is not registered in assets/manifest.json`);
      }
      if (isProjectOwned(entry)) return null;
      if (entry.sha256 && entry.sha256 !== hash) {
        throw new Error(`Art guard: ${path} hash ${hash} does not match manifest ${entry.sha256}`);
      }
      if (entry.status === 'internal-review') {
        throw new Error(`Art guard: ${path} is internal-review and cannot ship`);
      }
      if (entry.status && entry.status !== 'approved') {
        throw new Error(`Art guard: ${path} status ${entry.status} blocks the build`);
      }
      return null;
    },
    generateBundle(_options, bundle) {
      for (const item of Object.values(bundle)) {
        if (item.type === 'asset' && IMAGE_EXT.test(item.fileName)) {
          const buf = typeof item.source === 'string' ? Buffer.from(item.source) : Buffer.from(item.source);
          assertBundledHash(digest(buf), item.fileName, assets);
        }
        if (item.type === 'asset' && item.fileName.endsWith('.css')) {
          const css = bundleItemText(item);
          if (css) scanBundledSourceForImages(css, item.fileName, assets);
        }
        if (item.type === 'chunk' || (item.type === 'asset' && item.fileName.endsWith('.js'))) {
          const src = bundleItemText(item);
          if (src) scanBundledSourceForImages(src, item.fileName, assets);
        }
      }
    },
  };
}