import {createHash} from 'node:crypto';
import {existsSync, readFileSync} from 'node:fs';
import {relative, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const repoRoot = resolve(fileURLToPath(new URL('.', import.meta.url)), '../../..');
const IMAGE_EXT = /\.(webp|png|svg|gif|jpe?g|avif)$/i;

/** PixiJS placeholder embedded in vendor chunks — not game artwork. */
const BENIGN_EMBEDDED_HASHES = new Set([
  '5e3d382db4dd83d59aa5742793ad6b7903409e865c83bcbc54835049f043bc15',
]);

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

export function scanBundledSourceForImages(source, label, assets) {
  if (typeof source !== 'string') return;
  for (const match of source.matchAll(/data:image\/([^;]+);base64,([^"'`\s)]+)/g)) {
    assertBundledHash(digest(Buffer.from(match[2], 'base64')), `${label} data:${match[1]}`, assets);
  }
  for (const match of source.matchAll(/data:image\/svg\+xml(?:;charset=utf-?8)?,([^"'`\s)]+)/g)) {
    assertBundledHash(digest(Buffer.from(decodeURIComponent(match[1]))), `${label} inline svg`, assets);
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
        if (item.type === 'asset' && item.fileName.endsWith('.css') && typeof item.source === 'string') {
          for (const match of item.source.matchAll(/url\(data:image\/[^)]+\)/g)) {
            const payload = match[0];
            const base64 = payload.match(/;base64,([^)]+)\)/);
            if (base64) {
              assertBundledHash(digest(Buffer.from(base64[1], 'base64')), `inline in ${item.fileName}`, assets);
            } else {
              const svg = payload.match(/data:image\/svg\+xml(?:;charset=utf-?8)?,([^)]+)\)/);
              if (svg) {
                assertBundledHash(digest(Buffer.from(decodeURIComponent(svg[1]))), `inline svg in ${item.fileName}`, assets);
              }
            }
          }
        }
        if ((item.type === 'chunk' || (item.type === 'asset' && item.fileName.endsWith('.js')))
          && item.source != null) {
          const src = typeof item.source === 'string' ? item.source : Buffer.from(item.source).toString('utf8');
          scanBundledSourceForImages(src, item.fileName, assets);
        }
      }
    },
  };
}